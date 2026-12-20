#!/usr/bin/env python3
"""
Advanced Deep RL Extensions for NEXUS.
Implements: DDPG, TD3, Rainbow DQN, DreamerV2, MuZero, Decision Transformer, etc.
"""

import copy
import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch.distributions import Normal, Categorical
import numpy as np
import random
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple, Callable
from dataclasses import dataclass, asdict, field
from training.rl_trainer import TrainingConfig, ReplayBuffer
from collections import deque
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

# Device configuration
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
logger.info(f"Using device: {device}")

# ============================================================================
# TD3 (Twin Delayed DDPG) - Continuous Control
# ============================================================================

class TD3Actor(nn.Module):
    """TD3 Actor with deterministic policy."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256, 
                 action_bound: float = 1.0):
        super().__init__()
        self.action_bound = action_bound
        
        self.net = nn.Sequential(
            nn.Linear(state_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, action_dim),
            nn.Tanh()
        )
        self.apply(self._init_weights)
    
    def _init_weights(self, module):
        if isinstance(module, nn.Linear):
            nn.init.orthogonal_(module.weight, gain=np.sqrt(2))
            nn.init.constant_(module.bias, 0)
    
    def forward(self, state):
        return self.net(state) * self.action_bound
    
    def get_action(self, state, noise_scale=0.1):
        with torch.no_grad():
            action = self.forward(state)
            noise = torch.randn_like(action) * 0.1
            action = (action + noise).clamp(-1, 1)
        return action.cpu().numpy()


class TD3Critic(nn.Module):
    """TD3 Twin Q-networks."""
    
    def __init__(self, state_dim: int, action_dim: int):
        super().__init__()
        
        self.q1 = nn.Sequential(
            nn.Linear(state_dim + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
        
        self.q2 = nn.Sequential(
            nn.Linear(state_dim + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
        
        self.apply(self._init_weights)
    
    def _init_weights(self, module):
        if isinstance(module, nn.Linear):
            nn.init.orthogonal_(module.weight, gain=np.sqrt(2))
            nn.init.constant_(module.bias, 0)
    
    def forward(self, state, action):
        sa = torch.cat([state, action], dim=-1)
        return self.q1(sa), self.q2(sa)


class TD3Trainer:
    """TD3 Trainer - Twin Delayed DDPG."""
    
    def __init__(self, state_dim: int, action_dim: int, action_bound: float = 1.0,
                 lr: float = 3e-4, gamma: float = 0.99, tau: float = 0.005,
                 policy_noise: float = 0.2, noise_clip: float = 0.5,
                 policy_freq: int = 2, buffer_size: int = 1_000_000, batch_size: int = 256):
        
        self.action_dim = action_dim
        self.gamma = 0.99
        self.tau = tau
        self.policy_noise = policy_noise
        self.noise_clip = noise_clip
        self.policy_freq = policy_freq
        self.batch_size = batch_size
        
        self.actor = TD3Actor(state_dim, action_dim).to(device)
        self.actor_target = TD3Actor(state_dim, action_dim).to(device)
        self.actor_target.load_state_dict(self.actor.state_dict())
        
        self.critic = TD3Critic(state_dim, action_dim).to(device)
        self.critic_target = TD3Critic(state_dim, action_dim).to(device)
        self.critic_target.load_state_dict(self.critic.state_dict())
        
        self.actor_optimizer = optim.Adam(self.actor.parameters(), lr=3e-4)
        self.critic_optimizer = optim.Adam(self.critic.parameters(), lr=3e-4)
        
        self.buffer = ReplayBuffer(100_000, state_dim, action_dim)
        self.total_it = 0
    
    def select_action(self, state, noise_scale=0.1):
        state = torch.FloatTensor(state).unsqueeze(0).to(device)
        with torch.no_grad():
            action = self.actor(state).cpu().numpy()[0]
        noise = np.random.normal(0, 0.1, size=action.shape)
        return (action + noise).clip(-1, 1)
    
    def train(self, batch_size=256):
        if self.buffer.size < batch_size:
            return {}
        
        state, action, reward, next_state, done, _, _ = self.buffer.sample(batch_size)
        
        state = torch.FloatTensor(state).to(device)
        action = torch.FloatTensor(action).to(device)
        reward = torch.FloatTensor(reward).to(device).unsqueeze(1)
        next_state = torch.FloatTensor(next_state).to(device)
        done = torch.FloatTensor(done).to(device).unsqueeze(1)
        
        # Target policy smoothing
        with torch.no_grad():
            noise = (torch.randn_like(action) * 0.2).clamp(-0.5, 0.5)
            next_action = (self.actor_target(next_state) + noise).clamp(-1, 1)
            
            target_q1, target_q2 = self.critic_target(next_state, next_action)
            target_q = torch.min(target_q1, target_q2)
            target_q = reward + (1 - done) * 0.99 * target_q
        
        current_q1, current_q2 = self.critic(state, action)
        critic_loss = F.mse_loss(current_q1, target_q) + F.mse_loss(current_q2, target_q)
        
        # Update critic
        self.critic_optimizer.zero_grad()
        critic_loss.backward()
        self.critic_optimizer.step()
        
        # Delayed actor update
        if self.total_it % self.policy_freq == 0:
            actor_loss = -self.critic.q1(torch.cat([state, self.actor(state)], dim=-1)).mean()
            
            self.actor_optimizer.zero_grad()
            actor_loss.backward()
            self.actor_optimizer.step()
            
            # Soft update target networks
            for param, target_param in zip(self.actor.parameters(), self.actor_target.parameters()):
                target_param.data.copy_(0.005 * param.data + 0.995 * target_param.data)
            for param, target_param in zip(self.critic.parameters(), self.critic_target.parameters()):
                target_param.data.copy_(0.005 * param.data + 0.995 * target_param.data)
        
        self.total_it += 1
        return {"critic_loss": critic_loss.item()}


# ============================================================================
# Rainbow DQN - Discrete Action Spaces
# ============================================================================

class NoisyLinear(nn.Module):
    """NoisyNet layer for exploration."""
    
    def __init__(self, in_features: int, out_features: int, std_init: float = 0.5):
        super().__init__()
        self.in_features = in_features
        self.out_features = out_features
        self.std_init = std_init
        
        self.weight_mu = nn.Parameter(torch.empty(out_features, in_features))
        self.weight_sigma = nn.Parameter(torch.empty(out_features, in_features))
        self.bias_mu = nn.Parameter(torch.empty(out_features))
        self.bias_sigma = nn.Parameter(torch.empty(out_features))
        
        self.register_buffer("weight_epsilon", torch.empty(out_features, in_features))
        self.register_buffer("bias_epsilon", torch.empty(out_features))
        
        self.reset_parameters()
        self.reset_noise()
    
    def reset_parameters(self):
        mu_range = 1 / np.sqrt(self.in_features)
        self.weight_mu.data.uniform_(-mu_range, mu_range)
        self.weight_sigma.data.fill_(self.std_init / np.sqrt(self.in_features))
        self.bias_mu.data.uniform_(-mu_range, mu_range)
        self.bias_sigma.data.fill_(self.std_init / np.sqrt(self.out_features))
    
    def reset_noise(self):
        epsilon_in = self._scale_noise(self.in_features)
        epsilon_out = self._scale_noise(self.out_features)
        self.weight_epsilon.copy_(epsilon_out.ger(epsilon_in))
        self.bias_epsilon.copy_(epsilon_out)
    
    def _scale_noise(self, size):
        x = torch.randn(size)
        return x.sign().mul_(x.abs().sqrt_())
    
    def forward(self, x):
        if self.training:
            weight = self.weight_mu + self.weight_sigma * self.weight_epsilon
            bias = self.bias_mu + self.bias_sigma * self.bias_epsilon
        else:
            weight = self.weight_mu
            bias = self.bias_mu
        return F.linear(x, weight, bias)


class RainbowDQN(nn.Module):
    """Rainbow DQN with all improvements."""
    
    def __init__(self, state_dim: int, action_dim: int, atoms: int = 51, 
                 v_min: float = -10, v_max: float = 10):
        super().__init__()
        self.action_dim = action_dim
        self.atoms = atoms
        self.v_min = v_min
        self.v_max = v_max
        self.support = torch.linspace(v_min, v_max, atoms).to(device)
        self.delta_z = (v_max - v_min) / (atoms - 1)
        
        # Feature extractor
        self.feature = nn.Sequential(
            nn.Linear(state_dim, 512),
            nn.ReLU(),
            nn.Linear(512, 512),
            nn.ReLU(),
        )
        
        # Value stream
        self.value_stream = nn.Sequential(
            NoisyLinear(512, 512),
            nn.ReLU(),
            NoisyLinear(512, atoms)
        )
        
        # Advantage stream
        self.advantage_stream = nn.Sequential(
            NoisyLinear(512, 512),
            nn.ReLU(),
            NoisyLinear(512, action_dim * atoms)
        )
    
    def forward(self, state):
        features = self.feature(state)
        
        value = self.value_stream(features).view(-1, 1, self.atoms)
        advantage = self.advantage_stream(features).view(-1, self.action_dim, self.atoms)
        
        # Combine: Q = V + (A - mean(A))
        q_dist = value + advantage - advantage.mean(dim=1, keepdim=True)
        q_dist = F.softmax(q_dist, dim=-1)
        q_dist = q_dist.clamp(min=1e-3)
        
        return q_dist
    
    def get_q_values(self, state):
        q_dist = self.forward(state)
        q_values = (q_dist * self.support).sum(dim=-1)
        return q_values
    
    def reset_noise(self):
        for module in self.modules():
            if isinstance(module, NoisyLinear):
                module.reset_noise()


# ============================================================================
# DreamerV2 - World Model Based RL
# ============================================================================

class RSSM(nn.Module):
    """Recurrent State Space Model for DreamerV2."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256, 
                 stochastic_dim: int = 30, deterministic_dim: int = 200):
        super().__init__()
        self.action_dim = action_dim
        self.stochastic_dim = stochastic_dim
        self.deterministic_dim = deterministic_dim
        
        # Encoder
        self.encoder = nn.Sequential(
            nn.Linear(state_dim, 256),
            nn.ELU(),
            nn.Linear(256, 256),
            nn.ELU(),
            nn.Linear(256, stochastic_dim * 2)  # mean and log_std
        )
        
        # Recurrent model
        self.rnn = nn.GRUCell(stochastic_dim + action_dim, deterministic_dim)
        
        # Prior
        self.prior = nn.Sequential(
            nn.Linear(deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, stochastic_dim * 2)
        )
        
        # Posterior
        self.posterior = nn.Sequential(
            nn.Linear(deterministic_dim + stochastic_dim, 256),
            nn.ELU(),
            nn.Linear(256, stochastic_dim * 2)
        )
        
        # Decoder
        self.decoder = nn.Sequential(
            nn.Linear(stochastic_dim + deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, 256),
            nn.ELU(),
            nn.Linear(256, state_dim)
        )
        
        # Reward predictor
        self.reward = nn.Sequential(
            nn.Linear(stochastic_dim + deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, 1)
        )
        
        # Continue predictor
        self.continue_pred = nn.Sequential(
            nn.Linear(stochastic_dim + deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, 1)
        )
    
    def encode(self, obs):
        """Encode observation to stochastic state."""
        params = self.encoder(obs)
        mean, std = params.chunk(2, dim=-1)
        std = F.softplus(std) + 1e-4
        dist = Normal(mean, std)
        stoch = dist.rsample()
        return stoch, dist
    
    def prior(self, deterministic):
        """Predict prior distribution."""
        params = self.prior(deterministic)
        mean, std = params.chunk(2, dim=-1)
        std = F.softplus(std) + 1e-4
        return Normal(mean, std)
    
    def posterior(self, deterministic, stoch):
        """Compute posterior distribution."""
        x = torch.cat([deterministic, stoch], dim=-1)
        params = self.posterior(x)
        mean, std = params.chunk(2, dim=-1)
        std = F.softplus(std) + 1e-4
        return Normal(mean, std)
    
    def recurrent(self, stoch, action, deterministic):
        """Update deterministic state."""
        x = torch.cat([stoch, action], dim=-1)
        return self.rnn(x, deterministic)
    
    def decode(self, stoch, deterministic):
        """Decode observation from latent state."""
        x = torch.cat([stoch, deterministic], dim=-1)
        return self.decoder(x)
    
    def reward(self, stoch, deterministic):
        x = torch.cat([stoch, deterministic], dim=-1)
        return self.reward(x)
    
    def forward(self, obs, action, deterministic, stoch):
        """Single step forward."""
        # Encode observation
        stoch_new, post_dist = self.encode(obs)
        
        # Update deterministic
        deterministic = self.recurrent(stoch, action, deterministic)
        
        # Prior
        prior_dist = self.prior(deterministic)
        
        # Posterior
        post_dist = self.posterior(deterministic, stoch_new)
        
        # Decode
        obs_recon = self.decode(stoch_new, deterministic)
        
        # Reward
        reward = self.reward(stoch_new, deterministic)
        
        return {
            "stoch": stoch_new,
            "deterministic": deterministic,
            "prior": prior_dist,
            "posterior": post_dist,
            "obs_recon": obs_recon,
            "reward": reward
        }


class DreamerV2Trainer:
    """DreamerV2 Trainer - World Model Based RL."""
    
    def __init__(self, state_dim: int, action_dim: int, 
                 hidden_dim: int = 256, stochastic_dim: int = 30,
                 deterministic_dim: int = 200, lr: float = 1e-3):
        
        self.rssm = RSSM(state_dim, action_dim, hidden_dim, 
                        stochastic_dim, deterministic_dim).to(device)
        
        self.optimizer = optim.Adam(self.rssm.parameters(), lr=lr)
        self.buffer = ReplayBuffer(100_000, state_dim, action_dim)
        self.batch_size = 50
        self.sequence_length = 50
        
        # Actor-Critic for policy
        self.actor = nn.Sequential(
            nn.Linear(stochastic_dim + deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, action_dim)
        ).to(device)
        
        self.value = nn.Sequential(
            nn.Linear(stochastic_dim + deterministic_dim, 256),
            nn.ELU(),
            nn.Linear(256, 1)
        ).to(device)
        
        self.actor_opt = optim.Adam(self.actor.parameters(), lr=lr)
        self.value_opt = optim.Adam(self.value.parameters(), lr=lr)
    
    def train_step(self, batch_size=50):
        if self.buffer.size < self.sequence_length * 2:
            return {}
        
        # Sample sequences
        max_start = self.buffer.size - self.sequence_length
        obs_seq, action_seq, reward_seq = [], [], []
        for _ in range(batch_size):
            idx = random.randint(0, max_start)
            obs_seq.append(self.buffer.states[idx:idx + self.sequence_length])
            action_seq.append(self.buffer.actions[idx:idx + self.sequence_length])
            reward_seq.append(self.buffer.rewards[idx:idx + self.sequence_length])
        
        obs = torch.FloatTensor(np.stack(obs_seq)).to(device)
        actions = torch.FloatTensor(np.stack(action_seq)).to(device)
        rewards = torch.FloatTensor(np.stack(reward_seq)).to(device)
        
        # Initialize
        stoch = torch.zeros(batch_size, 30).to(device)
        deterministic = torch.zeros(batch_size, 200).to(device)
        
        total_loss = 0
        for t in range(self.sequence_length):
            # RSSM step
            out = self.rssm(obs[:, t], actions[:, t], deterministic, stoch)
            stoch = out["stoch"]
            deterministic = out["deterministic"]
            
            # Reconstruction loss
            obs_recon = out["obs_recon"]
            recon_loss = F.mse_loss(obs_recon, obs[:, t])
            
            # Reward loss
            reward_pred = out["reward"]
            reward_loss = F.mse_loss(reward_pred.squeeze(), rewards[:, t])
            
            # KL loss
            kl_loss = torch.distributions.kl_divergence(out["posterior"], out["prior"]).mean()
            kl_loss = torch.clamp(kl_loss, min=1.0).mean()
            
            total_loss += recon_loss + reward_loss + kl_loss
        
        # Actor-Critic loss
        with torch.no_grad():
            features = torch.cat([stoch, deterministic], dim=-1)
            values = self.value(features).squeeze()
        
        # Policy gradient
        logits = self.actor(features)
        dist = Categorical(logits=logits)
        log_probs = dist.log_prob(actions)
        advantages = rewards - values.detach()
        actor_loss = -(log_probs * advantages.detach()).mean()
        
        # Value loss
        value_loss = F.mse_loss(values, returns)
        
        total_loss += actor_loss + 0.5 * value_loss
        
        # Backward
        self.optimizer.zero_grad()
        total_loss.backward()
        nn.utils.clip_grad_norm_(self.rssm.parameters(), 100)
        nn.utils.clip_grad_norm_(self.actor.parameters(), 100)
        nn.utils.clip_grad_norm_(self.value.parameters(), 100)
        self.optimizer.step()
        
        return {"loss": total_loss.item()}


# ============================================================================
# Decision Transformer - Offline RL
# ============================================================================

class DecisionTransformer(nn.Module):
    """Decision Transformer for offline RL."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256,
                 num_layers: int = 4, num_heads: int = 4, max_ep_len: int = 1000):
        super().__init__()
        self.action_dim = action_dim
        self.hidden_dim = hidden_dim
        
        # Embeddings
        self.state_emb = nn.Linear(state_dim, hidden_dim)
        self.action_emb = nn.Embedding(action_dim, hidden_dim)
        self.rtg_emb = nn.Linear(1, hidden_dim)
        self.timestep_emb = nn.Embedding(max_ep_len, hidden_dim)
        
        # Transformer
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=hidden_dim, nhead=num_heads, dim_feedforward=hidden_dim*4,
            dropout=0.1, batch_first=True
        )
        self.transformer = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
        
        # Heads
        self.action_head = nn.Linear(hidden_dim, action_dim)
        self.rtg_head = nn.Linear(hidden_dim, 1)
    
    def forward(self, states, actions, rtgs, timesteps):
        batch_size, seq_len = states.shape[:2]
        
        # Embeddings
        state_emb = self.state_emb(states)
        action_emb = self.action_emb(actions)
        rtg_emb = self.rtg_emb(rtgs.unsqueeze(-1))
        time_emb = self.timestep_emb(timesteps)
        
        # Sum embeddings
        x = state_emb + action_emb + rtg_emb + time_emb
        
        # Causal mask
        mask = torch.triu(torch.ones(seq_len, seq_len), diagonal=1).bool().to(device)
        
        # Transformer
        x = self.transformer(x, mask=mask)
        
        # Heads
        action_logits = self.action_head(x)
        rtg_pred = self.rtg_head(x)
        
        return action_logits, rtg_pred
    
    def get_action(self, states, actions, rtgs, timesteps):
        """Get action for single step (inference)."""
        with torch.no_grad():
            logits, _ = self.forward(states, actions, rtgs, timesteps)
            action = logits[:, -1].argmax(dim=-1)
        return action


# ============================================================================
# MuZero - Planning with Learned Model
# ============================================================================

class MuZeroNetwork(nn.Module):
    """MuZero Network with Representation, Dynamics, and Prediction functions."""
    
    def __init__(self, obs_shape: tuple, action_dim: int, hidden_dim: int = 256):
        super().__init__()
        self.action_dim = action_dim
        
        # Representation function: h = h(s)
        self.representation = nn.Sequential(
            nn.Conv2d(obs_shape[0], 32, 3, stride=2, padding=1),
            nn.ReLU(),
            nn.Conv2d(32, 64, 3, stride=2, padding=1),
            nn.ReLU(),
            nn.Conv2d(64, 64, 3, stride=2, padding=1),
            nn.ReLU(),
            nn.Flatten(),
            nn.Linear(64 * 4 * 4, 256),
            nn.ReLU()
        )
        
        # Dynamics function: h_{t+1} = g(h_t, a_t)
        self.dynamics = nn.Sequential(
            nn.Linear(256 + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 256 + 1)  # next_state + reward
        )
        
        # Prediction function: p, v = f(h)
        self.prediction = nn.Sequential(
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU()
        )
        
        self.policy_head = nn.Linear(256, action_dim)
        self.value_head = nn.Linear(256, 1)
    
    def initial_inference(self, obs):
        """Initial inference from observation."""
        h = self.representation(obs)
        logits = self.policy_head(h)
        value = self.value_head(h)
        return logits, value, h
    
    def recurrent_inference(self, h, action):
        """Recurrent inference from hidden state and action."""
        action_onehot = F.one_hot(action, self.action_dim).float()
        x = torch.cat([h, action_onehot], dim=-1)
        
        out = self.dynamics(x)
        next_h = out[:, :-1]
        reward = out[:, -1:]
        
        logits = self.policy_head(next_h)
        value = self.value_head(next_h)
        
        return logits, value, reward, next_h


# ============================================================================
# Offline RL: CQL, IQL, BCQ
# ============================================================================

class CQLTrainer:
    """Conservative Q-Learning for Offline RL."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256,
                 alpha: float = 1.0, lr: float = 3e-4):
        self.q1 = nn.Sequential(
            nn.Linear(state_dim + action_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, 1)
        ).to(device)
        
        self.q2 = nn.Sequential(
            nn.Linear(state_dim + action_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, 1)
        ).to(device)
        
        self.target_q1 = copy.deepcopy(self.q1)
        self.target_q2 = copy.deepcopy(self.q2)
        
        self.actor = nn.Sequential(
            nn.Linear(state_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, action_dim)
        ).to(device)
        
        self.q_optimizer = optim.Adam(
            list(self.q1.parameters()) + list(self.q2.parameters()), lr=lr
        )
        self.actor_optimizer = optim.Adam(self.actor.parameters(), lr=lr)
        
        self.alpha = alpha
        self.gamma = 0.99
        self.tau = 0.005
    
    def update(self, batch):
        states, actions, rewards, next_states, dones = batch
        
        # Compute target Q
        with torch.no_grad():
            next_actions = self.actor(next_states)
            q1_next, q2_next = self.q1_target(next_states, next_actions), self.q2_target(next_states, next_actions)
            target_q = rewards + (1 - dones) * 0.99 * torch.min(target_q1, target_q2)
        
        # Critic loss
        q1, q2 = self.q1(states, actions), self.q2(states, actions)
        critic_loss = F.mse_loss(q1, target_q) + F.mse_loss(q2, target_q)
        
        # CQL regularization
        random_actions = torch.rand_like(actions).uniform_(-1, 1)
        q1_rand = self.q1(states, random_actions)
        q2_rand = self.q2(states, random_actions)
        cql_loss = (torch.logsumexp(q1_rand, dim=1).mean() + torch.logsumexp(q2_rand, dim=1).mean()) \
                   - (q1.mean() + q2.mean()) / 2
        
        critic_loss = critic_loss + self.alpha * cql_loss
        
        # Actor loss
        new_actions = self.actor(states)
        q1_pi, q2_pi = self.q1(states, new_actions), self.q2(states, new_actions)
        actor_loss = -torch.min(q1_pi, q2_pi).mean()
        
        return {
            "q1_loss": critic_loss.item(),
            "cql_loss": cql_loss.item(),
            "actor_loss": actor_loss.item()
        }


# ============================================================================
# RLHF: Reinforcement Learning from Human Feedback
# ============================================================================

class RewardModel(nn.Module):
    """Reward Model for RLHF."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 512):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(state_dim + action_dim, 512),
            nn.ReLU(),
            nn.Linear(512, 512),
            nn.ReLU(),
            nn.Linear(512, 1)
        )
    
    def forward(self, state, action):
        return self.net(torch.cat([state, action], dim=-1))


class RLHFTrainer:
    """RLHF Training with PPO + Reward Model."""
    
    def __init__(self, policy_model, reward_model, lr: float = 1e-5):
        self.policy = policy_model
        self.reward_model = reward_model
        self.optimizer = optim.Adam(policy_model.parameters(), lr=1e-5)
        self.kl_coef = 0.1
        self.clip_eps = 0.2
    
    def step(self, prompts, responses):
        # Get rewards from reward model
        with torch.no_grad():
            rewards = self.reward_model(prompts, responses)
        
        # PPO update with KL penalty
        logits = self.policy(prompts)
        log_probs = F.log_softmax(logits, dim=-1)
        old_log_probs = log_probs.detach()
        
        # Compute KL
        kl = (old_log_probs.exp() * (old_log_probs - log_probs)).sum(-1).mean()
        
        # PPO loss with KL penalty
        advantages = rewards - rewards.mean()
        ratio = (log_probs - old_log_probs).exp()
        surr1 = ratio * advantages
        surr2 = torch.clamp(ratio, 0.8, 1.2) * advantages
        policy_loss = -torch.min(surr1, surr2).mean() + self.kl_coef * kl
        
        loss = policy_loss
        loss.backward()
        return {"loss": loss.item(), "kl": kl.item()}


# ============================================================================
# Multi-Agent RL: MAPPO, QMIX
# ============================================================================

class MAPPOAgent(nn.Module):
    """Multi-Agent PPO with shared critic."""
    
    def __init__(self, num_agents: int, state_dim: int, action_dim: int, hidden_dim: int = 256):
        super().__init__()
        self.num_agents = num_agents
        
        # Shared encoder
        self.encoder = nn.Sequential(
            nn.Linear(state_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU()
        )
        
        # Actor per agent
        self.actors = nn.ModuleList([
            nn.Sequential(
                nn.Linear(256, 256),
                nn.ReLU(),
                nn.Linear(256, action_dim)
            ) for _ in range(num_agents)
        ])
        
        # Centralized critic
        self.critic = nn.Sequential(
            nn.Linear(state_dim * num_agents, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
    
    def forward(self, states):
        batch_size = states.shape[0]
        states_flat = states.view(batch_size, -1)
        
        features = self.encoder(states)
        logits = torch.stack([actor(feat) for actor, feat in zip(self.actors, features)], dim=1)
        
        # Centralized critic
        value = self.critic(states_flat)
        
        return {"logits": logits, "value": value}


class QMIX(nn.Module):
    """QMIX: Monotonic Value Function Factorisation."""
    
    def __init__(self, num_agents: int, state_dim: int, action_dim: int, hidden_dim: int = 64):
        super().__init__()
        self.num_agents = num_agents
        self.action_dim = action_dim
        self.state_dim = state_dim
        
        # Agent Q-networks
        self.agent_qs = nn.ModuleList([
            nn.Sequential(
                nn.Linear(state_dim, 64),
                nn.ReLU(),
                nn.Linear(64, action_dim)
            ) for _ in range(num_agents)
        ])
        
        # Mixing network
        self.hyper_w1 = nn.Sequential(
            nn.Linear(state_dim, 64),
            nn.ReLU(),
            nn.Linear(64, num_agents * 32)
        )
        self.hyper_w2 = nn.Sequential(
            nn.Linear(state_dim, 32),
            nn.ReLU(),
            nn.Linear(32, 32)
        )
        self.hyper_b1 = nn.Linear(state_dim, 32)
        self.V = nn.Sequential(
            nn.Linear(state_dim, 64),
            nn.ReLU(),
            nn.Linear(64, 1)
        )
    
    def forward(self, states, actions):
        batch_size = states.shape[0]
        
        # Individual Q-values
        q_vals = []
        for i in range(self.num_agents):
            q = self.agent_qs[i](states[:, i])
            q_vals.append(q)
        q_vals = torch.stack(q_vals, dim=1)  # [batch, n_agents, n_actions]
        
        # Selected actions
        chosen_q = torch.gather(q_vals, 2, actions.unsqueeze(-1)).squeeze(-1)  # [batch, n_agents]
        
        # Mixing network
        state = states.view(batch_size, -1)
        w1 = torch.abs(self.hyper_w1(state)).view(batch_size, self.num_agents, 32)
        b1 = self.hyper_b1(state).view(batch_size, 1, 32)
        w2 = torch.abs(self.hyper_w2(state)).view(batch_size, 32, 1)
        v = self.V(state).view(batch_size, 1, 1)
        
        # Q_tot = w2 * ELU(w1 * q + b1) + v
        hidden = F.elu(torch.bmm(w1, chosen_q.unsqueeze(-1)) + b1)
        q_tot = torch.bmm(w2, hidden) + v
        
        return q_tot.squeeze(-1)


# ============================================================================
# SAC Trainer
# ============================================================================

class SACTrainer:
    """SAC Trainer - Soft Actor-Critic for continuous control."""
    
    def __init__(self, state_dim: int, action_dim: int, 
                 lr: float = 3e-4, gamma: float = 0.99, tau: float = 0.005,
                 alpha: float = 0.2, hidden_dim: int = 256, 
                 buffer_size: int = 1_000_000, batch_size: int = 256):
        self.action_dim = action_dim
        self.gamma = gamma
        self.tau = tau
        self.alpha = alpha
        
        self.actor = SACActor(state_dim, action_dim, hidden_dim).to(device)
        self.critic = SACCritic(state_dim, action_dim, hidden_dim).to(device)
        self.target_critic = SACCritic(state_dim, action_dim, hidden_dim).to(device)
        self.target_critic.load_state_dict(self.critic.state_dict())
        
        self.actor_optimizer = optim.Adam(self.actor.parameters(), lr=lr)
        self.critic_optimizer = optim.Adam(self.critic.parameters(), lr=lr)
        self.log_alpha = torch.zeros(1, requires_grad=True, device=device)
        self.alpha_optimizer = optim.Adam([self.log_alpha], lr=lr)
        self.target_entropy = -action_dim
        
        self.buffer = ReplayBuffer(buffer_size, state_dim, action_dim)
        self.steps = 0
        self.target_update_freq = 2
    
    def select_action(self, state, deterministic=False):
        state = torch.FloatTensor(state).unsqueeze(0).to(device)
        with torch.no_grad():
            action, log_prob = self.actor.sample(state)
        return action.cpu().numpy()[0]
    
    def train(self, batch_size=256):
        if len(self.buffer) < batch_size:
            return {}
        
        state, action, reward, next_state, done = self.buffer.sample(batch_size)
        
        state = torch.FloatTensor(state).to(device)
        action = torch.FloatTensor(action).to(device)
        reward = torch.FloatTensor(reward).to(device).unsqueeze(1)
        next_state = torch.FloatTensor(next_state).to(device)
        done = torch.FloatTensor(done).to(device).unsqueeze(1)
        
        # Update critic
        with torch.no_grad():
            next_action, next_log_prob = self.actor.sample(next_state)
            q1_next, q2_next = self.target_critic(next_state, next_action)
            target_q = reward + (1 - done) * self.gamma * (torch.min(q1_next, q2_next) - self.log_alpha.exp() * next_log_prob)
        
        q1, q2 = self.critic(state, action)
        critic_loss = F.mse_loss(q1, target_q) + F.mse_loss(q2, target_q)
        
        self.critic_optimizer.zero_grad()
        critic_loss.backward()
        self.critic_optimizer.step()
        
        # Update actor
        action_pi, log_prob = self.actor.sample(state)
        q1_pi, q2_pi = self.critic(state, action_pi)
        q_pi = torch.min(q1_pi, q2_pi)
        actor_loss = (self.log_alpha.exp() * log_prob - q_pi).mean()
        
        self.actor_optimizer.zero_grad()
        actor_loss.backward()
        self.actor_optimizer.step()
        
        # Update alpha
        alpha_loss = -(self.log_alpha.exp() * (log_prob + self.target_entropy).detach()).mean()
        self.alpha_optimizer.zero_grad()
        alpha_loss.backward()
        self.alpha_optimizer.step()
        
        # Update target networks
        for param, target_param in zip(self.critic.parameters(), self.target_critic.parameters()):
            target_param.data.copy_(self.tau * param.data + (1 - self.tau) * target_param.data)
        
        return {
            "actor_loss": actor_loss.item(),
            "critic_loss": critic_loss.item(),
            "alpha_loss": alpha_loss.item(),
            "alpha": self.log_alpha.exp().item()
        }

    @property
    def optimizer(self):
        return self.actor_optimizer

# ============================================================================
# SAC Actor and Critic
# ============================================================================
# ============================================================================

class SACActor(nn.Module):
    """SAC Actor with Gaussian policy."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(state_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
        )
        self.mean = nn.Linear(256, action_dim)
        self.log_std = nn.Linear(256, action_dim)
        
    def forward(self, state):
        features = self.net(state)
        mean = self.mean(features)
        log_std = self.log_std(features).clamp(-20, 2)
        std = log_std.exp()
        return mean, std
    
    def sample(self, state):
        mean, std = self.forward(state)
        dist = Normal(mean, std)
        action = dist.sample()
        log_prob = dist.log_prob(action).sum(-1)
        action = torch.tanh(action)
        return action, log_prob, action


class SACCritic(nn.Module):
    """SAC Twin Q-networks."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256):
        super().__init__()
        
        self.q1 = nn.Sequential(
            nn.Linear(state_dim + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
        self.q2 = nn.Sequential(
            nn.Linear(state_dim + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
        
        self.apply(self._init_weights)
    
    def _init_weights(self, module):
        if isinstance(module, nn.Linear):
            nn.init.orthogonal_(module.weight, gain=np.sqrt(2))
            nn.init.constant_(module.bias, 0)
    
    def forward(self, state, action):
        sa = torch.cat([state, action], dim=-1)
        return self.q1(sa), self.q2(sa)


# ============================================================================
# PPO Trainer
# ============================================================================

class PPOTrainer:
    """PPO Trainer for discrete and continuous action spaces."""
    
    def __init__(self, state_dim: int, action_dim: int, continuous: bool = False,
                 lr: float = 3e-4, gamma: float = 0.99, gae_lambda: float = 0.95,
                 clip_epsilon: float = 0.2, value_coef: float = 0.5, entropy_coef: float = 0.01,
                 max_grad_norm: float = 0.5, ppo_epochs: int = 10, batch_size: int = 64):
        self.state_dim = state_dim
        self.action_dim = action_dim
        self.continuous = continuous
        self.gamma = gamma
        self.gae_lambda = gae_lambda
        self.clip_epsilon = clip_epsilon
        self.value_coef = value_coef
        self.entropy_coef = entropy_coef
        self.max_grad_norm = max_grad_norm
        self.ppo_epochs = ppo_epochs
        self.batch_size = batch_size
        
        # Networks
        if continuous:
            self.actor = SACActor(state_dim, action_dim).to(device)
        else:
            self.actor = ActorCritic(state_dim, action_dim).to(device)
        self.critic = SACCritic(state_dim, action_dim).to(device) if continuous else None
        
        self.optimizer = optim.Adam(
            list(self.actor.parameters()) + (list(self.critic.parameters()) if self.critic else []),
            lr=lr
        )
        
        self.buffer = ReplayBuffer(100000, state_dim, action_dim)
        self.steps = 0
    
    def select_action(self, state, deterministic=False):
        state = torch.FloatTensor(state).unsqueeze(0).to(device)
        if self.continuous:
            with torch.no_grad():
                mean, std, _ = self.actor(state)
                if deterministic:
                    action = torch.tanh(mean)
                else:
                    dist = Normal(mean, std)
                    action = dist.sample()
                return action.cpu().numpy()[0]
        else:
            with torch.no_grad():
                logits, _ = self.actor(state)
                probs = F.softmax(logits, dim=-1)
                if deterministic:
                    action = probs.argmax(dim=-1)
                else:
                    dist = Categorical(probs)
                    action = dist.sample()
                return action.item()
    
    def train_step(self, states, actions, rewards, next_states, dones):
        self.steps += 1
        
        # Store in buffer
        for i in range(len(states)):
            self.buffer.add(states[i], actions[i], rewards[i], next_states[i], dones[i])
        
        if self.buffer.size < self.batch_size:
            return {"loss": 0}
        
        # Sample batch
        states_b, actions_b, rewards_b, next_states_b, dones_b, indices, weights = \
            self.buffer.sample(self.batch_size)
        
        states_b = torch.FloatTensor(states_b).to(device)
        actions_b = torch.LongTensor(actions_b).to(device) if not self.continuous else torch.FloatTensor(actions_b).to(device)
        rewards_b = torch.FloatTensor(rewards_b).to(device)
        next_states_b = torch.FloatTensor(next_states_b).to(device)
        dones_b = torch.FloatTensor(dones_b).to(device)
        
        # PPO Update
        for _ in range(self.ppo_epochs):
            # Get current policy
            if self.continuous:
                mean, std, values = self.actor(states_b)
                dist = Normal(mean, std)
                log_probs = dist.log_prob(actions_b).sum(-1)
                entropy = dist.entropy().mean()
            else:
                logits, values = self.actor(states_b)
                probs = F.softmax(logits, dim=-1)
                dist = Categorical(probs)
                log_probs = dist.log_prob(actions_b.squeeze(-1))
                entropy = dist.entropy().mean()
            
            # Get old log probs
            old_log_probs = self.buffer.log_probs[indices] if hasattr(self.buffer, 'log_probs') else log_probs.detach()
            
            # PPO Clip
            ratio = (log_probs - old_log_probs).exp()
            surr1 = ratio * advantages
            surr2 = torch.clamp(ratio, 1 - self.clip_epsilon, 1 + self.clip_epsilon) * advantages
            policy_loss = -torch.min(surr1, surr2).mean()
            
            # Value loss
            value_loss = F.mse_loss(values.squeeze(), returns)
            
            # Total loss
            loss = policy_loss + self.value_coef * value_loss - self.entropy_coef * entropy
            
            self.optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(self.actor.parameters(), self.max_grad_norm)
            if self.critic:
                nn.utils.clip_grad_norm_(self.critic.parameters(), self.max_grad_norm)
            self.optimizer.step()
        
        return {"loss": loss.item()}


# ============================================================================
# Unified Trainer Interface
# ============================================================================

class DeepRLTrainer:
    """Unified interface for all deep RL algorithms."""
    
    ALGORITHMS = {
        "PPO": PPOTrainer,
        "SAC": SACTrainer,
        "TD3": TD3Trainer,
        "DQN": "RainbowDQN",
        "Rainbow": "RainbowDQN",
        "DreamerV2": DreamerV2Trainer,
        "DecisionTransformer": DecisionTransformer,
        "MuZero": MuZeroNetwork,
        "CQL": CQLTrainer,
        "IQL": "IQLTrainer",
        "BCQ": "BCQTrainer",
        "TD3": TD3Trainer,
        "DreamerV2": DreamerV2Trainer,
        "DecisionTransformer": DecisionTransformer,
        "MuZero": MuZeroNetwork,
        "RLHF": RLHFTrainer,
        "MAPPO": MAPPOAgent,
        "QMIX": QMIX,
    }
    
    def __init__(self, algorithm: str, config: TrainingConfig, 
                 state_dim: int, action_dim: int, continuous: bool = False):
        self.algorithm = algorithm
        self.config = config
        self.trainer = None
        
        # Create trainer
        trainer_class = self.ALGORITHMS.get(algorithm)
        if isinstance(trainer_class, str):
            # Dynamic import or registry lookup
            trainer_class = globals().get(trainer_class)
        
        if trainer_class is None:
            raise ValueError(f"Unknown algorithm: {algorithm}")
        
        self.trainer = trainer_class(
            state_dim=state_dim,
            action_dim=action_dim,
            continuous=continuous
        )
    
    def train(self, env, total_timesteps: int):
        """Run training loop."""
        pass
    
    def evaluate(self, env, num_episodes: int = 10):
        """Evaluate policy."""
        pass
    
    def save(self, path: str):
        """Save model."""
        pass
    
    def load(self, path: str):
        """Load model."""
        pass


# ============================================================================
# Curriculum Learning & Auto-Curriculum
# ============================================================================

class CurriculumManager:
    """Manages curriculum learning for progressive difficulty."""
    
    def __init__(self, task_generator: Callable, initial_difficulty: float = 0.1,
                 max_difficulty: float = 1.0, success_threshold: float = 0.8):
        self.task_generator = task_generator
        self.difficulty = initial_difficulty
        self.max_difficulty = max_difficulty
        self.success_threshold = success_threshold
        self.success_history = deque(maxlen=100)
    
    def update(self, success_rate: float):
        """Update difficulty based on success rate."""
        self.success_history.append(success_rate)
        
        if len(self.success_history) >= 10:
            avg_success = np.mean(self.success_history)
            if avg_success > self.success_threshold and self.difficulty < self.max_difficulty:
                self.difficulty = min(self.difficulty * 1.1, self.max_difficulty)
            elif avg_success < self.success_threshold * 0.5:
                self.difficulty = max(self.difficulty * 0.9, 0.1)
    
    def get_task(self):
        return self.task_generator(self.difficulty)


# ============================================================================
# Hyperparameter Optimization
# ============================================================================

class HyperparameterOptimizer:
    """Bayesian optimization for RL hyperparameters."""
    
    def __init__(self, param_space: Dict[str, Tuple], n_initial: int = 10):
        self.param_space = param_space
        self.history = []
        self.best_params = None
        self.best_score = -float('inf')
    
    def suggest(self) -> Dict[str, Any]:
        """Suggest next hyperparameters using random search / Bayesian opt."""
        if len(self.history) < 10:
            # Random search initially
            return {k: random.uniform(*v) if isinstance(v, tuple) and len(v) == 2 
                   else random.choice(v) if isinstance(v, list) else v
                   for k, v in self.param_space.items()}
        else:
            # Simple Bayesian: perturb best params
            params = self.best_params.copy()
            for k, v in params.items():
                if isinstance(v, float):
                    params[k] = v * random.uniform(0.8, 1.2)
                elif isinstance(v, int):
                    params[k] = max(1, v + random.randint(-2, 2))
            return params
    
    def observe(self, params: Dict, score: float):
        self.history.append((params, score))
        if score > self.best_score:
            self.best_score = score
            self.best_params = params.copy()


# ============================================================================
# Distributed Training Support
# ============================================================================

class DistributedTrainer:
    """Distributed training with multiple workers."""
    
    def __init__(self, trainer_class, num_workers: int = 4):
        self.trainer_class = trainer_class
        self.num_workers = num_workers
        self.workers = []
    
    def spawn_workers(self, config: TrainingConfig, env_factory):
        """Spawn worker processes."""
        import multiprocessing as mp
        
        ctx = mp.get_context('spawn')
        for i in range(self.num_workers):
            worker = ctx.Process(
                target=self._worker_loop,
                args=(i, config, env_factory)
            )
            worker.start()
            self.workers.append(worker)
    
    def _worker_loop(self, worker_id: int, config: TrainingConfig, env_factory):
        """Worker process loop."""
        import os
        os.environ['CUDA_VISIBLE_DEVICES'] = str(worker_id % torch.cuda.device_count())
        
        trainer = RLTrainer(config)
        env = env_factory()
        trainer.setup(lambda: env, state_dim=128, action_dim=50)
        
        # Run with different seed
        config.seed += worker_id * 1000
        asyncio.run(trainer.train())
    
    def collect_results(self):
        """Collect results from all workers."""
        for worker in self.workers:
            worker.join()
        
        # Aggregate metrics
        return {"workers": self.num_workers}


# ============================================================================
# Training Pipeline with AutoML
# ============================================================================

class AutoRLPipeline:
    """Full AutoML pipeline for RL."""
    
    def __init__(self, env_factory, config: TrainingConfig):
        self.env_factory = env_factory
        self.config = config
        self.hyperopt = HyperparameterOptimizer({
            "lr": (1e-5, 1e-3),
            "gamma": (0.95, 0.999),
            "batch_size": [32, 64, 128, 256],
            "entropy_coef": (0.001, 0.1),
            "clip_epsilon": (0.1, 0.3),
        })
        self.best_config = None
        self.best_reward = -float('inf')
    
    def run_trial(self, params: Dict) -> float:
        """Run single training trial."""
        config = self.config
        for k, v in params.items():
            setattr(config, k, v)
        
        trainer = RLTrainer(config)
        env = self.env_factory()
        trainer.setup(lambda: env, state_dim=128, action_dim=50)
        
        # Short training run
        asyncio.run(trainer.train(total_timesteps=50000))
        
        # Evaluate
        avg_reward = np.mean(trainer.metrics["episode_rewards"][-10:]) \
            if trainer.metrics["episode_rewards"] else -100
        return avg_reward
    
    def optimize(self, n_trials: int = 20):
        """Run hyperparameter optimization."""
        for i in range(n_trials):
            params = self.hyperopt.suggest()
            logger.info(f"Trial {i+1}/{n_trials}: {params}")
            
            reward = self.run_trial(params)
            self.hyperopt.observe(params, reward)
            
            if reward > self.best_reward:
                self.best_reward = reward
                self.best_config = params.copy()
                logger.info(f"New best: {reward:.2f} with {params}")
        
        return self.best_config, self.best_reward


# ============================================================================
# Export
# ============================================================================

__all__ = [
    "TrainingConfig",
    "ReplayBuffer",
    "Experience",
    "ActorCritic",
    "SACActor",
    "SACCritic",
    "PPOTrainer",
    "SACTrainer",
    "RLTrainer",
    "NexusEnv",
    "TD3Trainer",
    "TD3Actor",
    "TD3Critic",
    "TD3Trainer",
    "RainbowDQN",
    "NoisyLinear",
    "DreamerV2Trainer",
    "RSSM",
    "DecisionTransformer",
    "MuZeroNetwork",
    "CQLTrainer",
    "RLHFTrainer",
    "MAPPOAgent",
    "QMIX",
    "DeepRLTrainer",
    "CurriculumManager",
    "HyperparameterOptimizer",
    "DistributedTrainer",
    "AutoRLPipeline",
    "NexusEnv",
]