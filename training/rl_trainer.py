#!/usr/bin/env python3
"""
Deep RL Training System for NEXUS Framework.
Implements PPO, SAC, and custom RL algorithms for agent training.
"""

import os
import json
import asyncio
import random
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
import torch.nn.functional as F
from torch.distributions import Categorical, Normal
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple, Callable
from dataclasses import dataclass, asdict, field
from collections import deque
import logging
from datetime import datetime
import time
from abc import ABC, abstractmethod

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Device configuration
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
logger.info(f"Using device: {device}")

@dataclass
class TrainingConfig:
    """Configuration for RL training."""
    algorithm: str = "PPO"  # PPO, SAC, A2C
    lr: float = 3e-4
    gamma: float = 0.99
    gae_lambda: float = 0.95
    clip_epsilon: float = 0.2
    value_loss_coef: float = 0.5
    entropy_coef: float = 0.01
    max_grad_norm: float = 0.5
    ppo_epochs: int = 10
    batch_size: int = 64
    buffer_size: int = 2048
    num_envs: int = 1
    total_timesteps: int = 1_000_000
    eval_freq: int = 10000
    save_freq: int = 50000
    log_freq: int = 1000
    seed: int = 42

@dataclass
class Experience:
    """Single experience tuple."""
    state: np.ndarray
    action: np.ndarray
    reward: float
    next_state: np.ndarray
    done: bool
    log_prob: float = 0.0
    value: float = 0.0

class ReplayBuffer:
    """Experience replay buffer with prioritized sampling."""
    
    def __init__(self, capacity: int, state_dim: int, action_dim: int, alpha: float = 0.6):
        self.capacity = capacity
        self.state_dim = state_dim
        self.action_dim = action_dim
        self.alpha = alpha
        
        self.states = np.zeros((capacity, state_dim), dtype=np.float32)
        self.actions = np.zeros((capacity, action_dim), dtype=np.float32)
        self.rewards = np.zeros(capacity, dtype=np.float32)
        self.next_states = np.zeros((capacity, state_dim), dtype=np.float32)
        self.dones = np.zeros(capacity, dtype=np.bool_)
        self.priorities = np.ones(capacity, dtype=np.float32)
        
        self.pos = 0
        self.size = 0
    
    def add(self, state, action, reward, next_state, done):
        self.states[self.pos] = state
        self.actions[self.pos] = action
        self.rewards[self.pos] = reward
        self.next_states[self.pos] = next_state
        self.dones[self.pos] = done
        self.priorities[self.pos] = max(self.priorities[:self.size].max(), 1.0) if self.size > 0 else 1.0
        
        self.pos = (self.pos + 1) % self.capacity
        self.size = min(self.size + 1, self.capacity)
    
    def sample(self, batch_size: int, beta: float = 0.4) -> Tuple:
        if self.size < batch_size:
            indices = np.random.choice(self.size, batch_size, replace=True)
        else:
            probs = self.priorities[:self.size] ** self.alpha
            probs /= probs.sum()
            indices = np.random.choice(self.size, batch_size, p=probs)
        
        weights = (self.size * probs[indices]) ** (-beta)
        weights /= weights.max()
        
        return (
            torch.FloatTensor(self.states[indices]).to(device),
            torch.FloatTensor(self.actions[indices]).to(device),
            torch.FloatTensor(self.rewards[indices]).to(device),
            torch.FloatTensor(self.next_states[indices]).to(device),
            torch.FloatTensor(self.dones[indices]).to(device),
            indices,
            torch.FloatTensor(weights).to(device)
        )
    
    def update_priorities(self, indices: np.ndarray, priorities: np.ndarray):
        self.priorities[indices] = priorities + 1e-6

class ActorCritic(nn.Module):
    """Actor-Critic network for PPO/A2C."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256, 
                 continuous: bool = False, action_bound: float = 1.0):
        super().__init__()
        self.continuous = continuous
        self.action_bound = action_bound
        
        # Shared feature extractor
        self.features = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
        )
        
        if continuous:
            self.actor_mean = nn.Linear(hidden_dim, action_dim)
            self.actor_log_std = nn.Parameter(torch.zeros(action_dim))
        else:
            self.actor = nn.Linear(hidden_dim, action_dim)
        
        self.critic = nn.Linear(hidden_dim, 1)
        
        # Initialize weights
        self.apply(self._init_weights)
    
    def _init_weights(self, module):
        if isinstance(module, nn.Linear):
            nn.init.orthogonal_(module.weight, gain=np.sqrt(2))
            nn.init.constant_(module.bias, 0)
    
    def forward(self, state):
        features = self.features(state)
        if self.continuous:
            mean = self.actor_mean(features)
            std = torch.exp(self.actor_log_std.clamp(-20, 2))
            return mean, std, self.critic(features)
        else:
            logits = self.actor(features)
            return logits, self.critic(features)
    
    def get_action(self, state, deterministic=False):
        if self.continuous:
            mean, std, value = self.forward(state)
            if deterministic:
                action = torch.tanh(mean) * self.action_bound
            else:
                dist = Normal(mean, std)
                action = dist.sample()
                action = torch.tanh(action) * self.action_bound
            log_prob = None
            return action, log_prob, value
        else:
            logits, value = self.forward(state)
            probs = F.softmax(logits, dim=-1)
            if deterministic:
                action = probs.argmax(dim=-1)
                log_prob = None
            else:
                dist = Categorical(probs)
                action = dist.sample()
                log_prob = dist.log_prob(action)
            return action, log_prob, value

class SACActor(nn.Module):
    """SAC Actor network."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256, 
                 action_bound: float = 1.0, log_std_min: float = -20, log_std_max: float = 2):
        super().__init__()
        self.action_bound = action_bound
        self.log_std_min = log_std_min
        self.log_std_max = log_std_max
        
        self.net = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
        )
        self.mean = nn.Linear(hidden_dim, action_dim)
        self.log_std = nn.Linear(hidden_dim, action_dim)
        
        self.apply(self._init_weights)
    
    def _init_weights(self, module):
        if isinstance(module, nn.Linear):
            nn.init.orthogonal_(module.weight, gain=np.sqrt(2))
            nn.init.constant_(module.bias, 0)
    
    def forward(self, state):
        features = self.net(state)
        mean = self.mean(features)
        log_std = self.log_std(features).clamp(self.log_std_min, self.log_std_max)
        std = log_std.exp()
        return mean, std
    
    def sample(self, state):
        mean, std = self.forward(state)
        normal = Normal(mean, std)
        x_t = normal.rsample()
        action = torch.tanh(x_t)
        log_prob = normal.log_prob(x_t) - torch.log(1 - action.pow(2) + 1e-6)
        log_prob = log_prob.sum(-1, keepdim=True)
        action = action * self.action_bound
        return action, log_prob, action

class SACCritic(nn.Module):
    """SAC Twin Q-networks."""
    
    def __init__(self, state_dim: int, action_dim: int, hidden_dim: int = 256):
        super().__init__()
        
        # Q1
        self.q1 = nn.Sequential(
            nn.Linear(state_dim + action_dim, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, 1)
        )
        
        # Q2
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
        q1 = self.q1(sa)
        q2 = self.q2(sa)
        return q1, q2

class PPOTrainer:
    """PPO Trainer implementation."""
    
    def __init__(self, config: TrainingConfig, state_dim: int, action_dim: int, 
                 continuous: bool = False):
        self.config = config
        self.continuous = continuous
        
        # Networks
        if continuous:
            self.actor = SACActor(config.state_dim, config.action_dim).to(device)
            self.critic = SACCritic(config.state_dim, config.action_dim).to(device)
        else:
            self.actor = ActorCritic(config.state_dim, config.action_dim).to(device)
        
        self.optimizer = optim.Adam(
            list(self.actor.parameters()) + list(self.critic.parameters()),
            lr=config.lr
        )
        
        self.buffer = ReplayBuffer(config.buffer_size, config.state_dim, config.action_dim)
        self.steps = 0
        self.episodes = 0
        self.best_reward = -float('inf')
    
    def compute_gae(self, rewards, values, dones, next_values, gamma=0.99, lam=0.95):
        """Generalized Advantage Estimation."""
        advantages = np.zeros_like(rewards)
        gae = 0
        for t in reversed(range(len(rewards))):
            if t == len(rewards) - 1:
                next_val = next_values[t]
            else:
                next_val = values[t + 1]
            delta = rewards[t] + 0.99 * next_val * (1 - dones[t]) - values[t]
            gae = delta + 0.99 * 0.95 * (1 - dones[t]) * gae
            advantages[t] = gae
        returns = advantages + values
        return advantages, returns
    
    def train_step(self, states, actions, rewards, next_states, dones):
        """Single training step."""
        self.steps += 1
        
        # Store in buffer
        for i in range(len(states)):
            self.buffer.add(states[i], actions[i], rewards[i], next_states[i], dones[i])
        
        if self.buffer.size < self.config.batch_size:
            return {"loss": 0}
        
        # Sample batch
        states_b, actions_b, rewards_b, next_states_b, dones_b, indices, weights = \
            self.buffer.sample(self.config.batch_size)
        
        # Convert to tensors
        with torch.no_grad():
            _, next_values = self.critic(next_states_b)
            _, values = self.critic(states_b)
        
        # Compute GAE
        advantages, returns = self.compute_gae(
            rewards_b.cpu().numpy(),
            values.cpu().numpy(),
            dones_b.cpu().numpy(),
            next_values.cpu().numpy()
        )
        
        advantages = torch.FloatTensor(advantages).to(device)
        returns = torch.FloatTensor(returns).to(device)
        
        # PPO Update
        for _ in range(self.config.ppo_epochs):
            # Get current policy
            if self.continuous:
                mean, std, values_new = self.actor(states_b)
                dist = Normal(mean, std)
                log_probs = dist.log_prob(actions_b).sum(-1)
                entropy = dist.entropy().mean()
            else:
                logits, values_new = self.actor(states_b)
                probs = F.softmax(logits, dim=-1)
                dist = Categorical(probs)
                log_probs = dist.log_prob(actions_b.squeeze(-1))
                entropy = dist.entropy().mean()
            
            # Get old log probs (from buffer)
            old_log_probs = self.buffer.log_probs[indices] if hasattr(self.buffer, 'log_probs') else log_probs.detach()
            
            # PPO Clip
            ratio = (log_probs - old_log_probs).exp()
            surr1 = ratio * advantages
            surr2 = torch.clamp(ratio, 1 - self.config.clip_epsilon, 
                               1 + self.config.clip_epsilon) * advantages
            policy_loss = -torch.min(surr1, surr2).mean()
            
            # Value loss
            value_loss = F.mse_loss(values_new.squeeze(), returns)
            
            # Total loss
            loss = policy_loss + self.config.value_loss_coef * value_loss \
                   - self.config.entropy_coef * entropy
            
            self.optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(self.actor.parameters(), self.config.max_grad_norm)
            nn.utils.clip_grad_norm_(self.critic.parameters(), self.config.max_grad_norm)
            self.optimizer.step()
        
        return {
            "policy_loss": policy_loss.item(),
            "value_loss": value_loss.item(),
            "entropy": entropy.item(),
            "loss": loss.item()
        }

class SACTrainer:
    """SAC Trainer implementation."""
    
    def __init__(self, config: TrainingConfig, state_dim: int, action_dim: int):
        self.config = config
        self.action_dim = action_dim
        
        self.actor = SACActor(config.state_dim, config.action_dim).to(device)
        self.critic = SACCritic(config.state_dim, config.action_dim).to(device)
        self.target_critic = SACCritic(config.state_dim, config.action_dim).to(device)
        self.target_critic.load_state_dict(self.critic.state_dict())
        
        self.log_alpha = torch.zeros(1, requires_grad=True, device=device)
        self.target_entropy = -action_dim
        
        self.actor_optimizer = optim.Adam(self.actor.parameters(), lr=config.lr)
        self.critic_optimizer = optim.Adam(self.critic.parameters(), lr=config.lr)
        self.alpha_optimizer = optim.Adam([self.log_alpha], lr=config.lr)
        
        self.buffer = ReplayBuffer(config.buffer_size, config.state_dim, config.action_dim)
        self.steps = 0
        self.target_update_freq = 2
    
    def train_step(self, states, actions, rewards, next_states, dones):
        self.steps += 1
        
        # Store
        for i in range(len(states)):
            self.buffer.add(states[i], actions[i], rewards[i], next_states[i], dones[i])
        
        if self.buffer.size < self.config.batch_size:
            return {"loss": 0}
        
        # Sample
        states_b, actions_b, rewards_b, next_states_b, dones_b, indices, weights = \
            self.buffer.sample(self.config.batch_size)
        rewards_b = rewards_b.unsqueeze(1)
        dones_b = dones_b.unsqueeze(1)
        
        # Update critic
        with torch.no_grad():
            next_actions, next_log_probs, _ = self.actor.sample(next_states_b)
            q1_next, q2_next = self.target_critic(next_states_b, next_actions)
            q_next = torch.min(q1_next, q2_next) - self.log_alpha.exp() * next_log_probs
            target_q = rewards_b + (1 - dones_b) * self.config.gamma * q_next
        
        q1, q2 = self.critic(states_b, actions_b)
        critic_loss = F.mse_loss(q1, target_q) + F.mse_loss(q2, target_q)
        
        self.critic_optimizer.zero_grad()
        critic_loss.backward()
        self.critic_optimizer.step()
        
        # Update actor
        actions_pi, log_probs, _ = self.actor.sample(states_b)
        q1_pi, q2_pi = self.critic(states_b, actions_pi)
        q_pi = torch.min(q1_pi, q2_pi)
        actor_loss = (self.log_alpha.exp() * log_probs - q_pi).mean()
        
        self.actor_optimizer.zero_grad()
        actor_loss.backward()
        self.actor_optimizer.step()
        
        # Update alpha
        alpha_loss = -(self.log_alpha.exp() * (log_probs + self.target_entropy).detach()).mean()
        
        self.alpha_optimizer.zero_grad()
        alpha_loss.backward()
        self.alpha_optimizer.step()
        
        # Update target networks
        if self.steps % self.target_update_freq == 0:
            for param, target_param in zip(self.critic.parameters(), 
                                           self.target_critic.parameters()):
                target_param.data.copy_(
                    0.005 * param.data + 0.995 * target_param.data
                )
        
        return {
            "actor_loss": actor_loss.item(),
            "critic_loss": critic_loss.item(),
            "alpha_loss": alpha_loss.item(),
            "alpha": self.log_alpha.exp().item()
        }
    
    @property
    def optimizer(self):
        return self.actor_optimizer

class RLTrainer:
    """High-level RL training manager."""
    
    def __init__(self, config: TrainingConfig):
        self.config = config
        self.trainer = None
        self.env = None
        self.metrics = {
            "episode_rewards": [],
            "episode_lengths": [],
            "losses": [],
            "eval_rewards": []
        }
    
    def setup(self, env_factory: Callable, state_dim: int, action_dim: int, continuous: bool = False):
        """Initialize trainer with environment."""
        self.env = env_factory()
        self.config.state_dim = state_dim
        self.config.action_dim = action_dim
        
        if self.config.algorithm == "PPO":
            self.trainer = PPOTrainer(self.config, state_dim, action_dim)
        elif self.config.algorithm == "SAC":
            self.trainer = SACTrainer(self.config, state_dim, action_dim)
        else:
            raise ValueError(f"Unknown algorithm: {self.config.algorithm}")
        
        # Set seeds
        random.seed(self.config.seed)
        np.random.seed(self.config.seed)
        torch.manual_seed(self.config.seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed(self.config.seed)
    
    async def train(self, total_timesteps: int = None):
        """Main training loop."""
        total_timesteps = total_timesteps or self.config.total_timesteps
        logger.info(f"Starting training for {total_timesteps} timesteps...")
        
        state = self.env.reset()
        episode_reward = 0
        episode_length = 0
        start_time = time.time()
        
        for timestep in range(total_timesteps):
            # Get action
            if self.config.algorithm == "SAC":
                action, log_prob, _ = self.trainer.actor.sample(
                    torch.FloatTensor(state).unsqueeze(0).to(device)
                )
                action = action.detach().cpu().numpy()[0]
                log_prob = log_prob.item()
            else:
                # PPO
                with torch.no_grad():
                    logits, _ = self.trainer.actor(
                        torch.FloatTensor(state).unsqueeze(0).to(device)
                    )
                    probs = F.softmax(logits, dim=-1)
                    dist = Categorical(probs)
                    action = dist.sample().item()
                    log_prob = dist.log_prob(torch.tensor(action)).item()
            
            # Environment step
            next_state, reward, done, info = self.env.step(action)
            
            # Train step
            loss_info = self.trainer.train_step(
                [state], [action], [reward], [next_state], [done]
            )
            
            state = next_state
            episode_reward += reward
            episode_length += 1
            self.metrics["losses"].append(loss_info)
            
            if done:
                self.metrics["episode_rewards"].append(episode_reward)
                self.metrics["episode_lengths"].append(episode_length)
                logger.info(f"Episode {len(self.metrics['episode_rewards'])}: "
                           f"reward={episode_reward:.2f}, length={episode_length}")
                
                # Log metrics
                if len(self.metrics["episode_rewards"]) % 10 == 0:
                    avg_reward = np.mean(self.metrics["episode_rewards"][-10:])
                    logger.info(f"Avg reward (last 10): {avg_reward:.2f}")
                
                state = self.env.reset()
                episode_reward = 0
                episode_length = 0
            
            # Evaluation
            if timestep % self.config.eval_freq == 0:
                await self._evaluate()
            
            # Save checkpoint
            if timestep % self.config.save_freq == 0:
                self.save_checkpoint(f"checkpoint_{timestep}.pt")
        
        logger.info("Training completed!")
        return self.metrics
    
    async def _evaluate(self, num_episodes: int = 5):
        """Evaluate current policy."""
        eval_rewards = []
        for _ in range(5):
            state = self.env.reset()
            episode_reward = 0
            done = False
            while not done:
                if self.config.algorithm == "SAC":
                    with torch.no_grad():
                        action, _, _ = self.trainer.actor.sample(
                            torch.FloatTensor(state).unsqueeze(0).to(device)
                        )
                        action = action.cpu().numpy()[0]
                else:
                    with torch.no_grad():
                        logits, _ = self.trainer.actor(
                            torch.FloatTensor(state).unsqueeze(0).to(device)
                        )
                        action = F.softmax(logits, dim=-1).argmax().item()
                
                state, reward, done, _ = self.env.step(action)
                episode_reward += reward
            
            eval_rewards.append(episode_reward)
        
        avg_reward = np.mean(eval_rewards)
        self.metrics["eval_rewards"].append(avg_reward)
        logger.info(f"Evaluation: avg_reward={avg_reward:.2f}")
        return avg_reward
    
    def save_checkpoint(self, path: str):
        """Save model checkpoint."""
        checkpoint = {
            "actor_state_dict": self.trainer.actor.state_dict(),
            "critic_state_dict": self.trainer.critic.state_dict(),
            "optimizer_state_dict": self.trainer.optimizer.state_dict(),
            "config": asdict(self.config),
            "metrics": self.metrics,
            "steps": self.trainer.steps
        }
        torch.save(checkpoint, path)
        logger.info(f"Checkpoint saved to {path}")
    
    def load_checkpoint(self, path: str):
        """Load model checkpoint."""
        checkpoint = torch.load(path, map_location=device)
        self.trainer.actor.load_state_dict(checkpoint["actor_state_dict"])
        self.trainer.critic.load_state_dict(checkpoint["critic_state_dict"])
        self.trainer.optimizer.load_state_dict(checkpoint["optimizer_state_dict"])
        self.metrics = checkpoint["metrics"]
        self.trainer.steps = checkpoint.get("steps", 0)
        logger.info(f"Checkpoint loaded from {path}")

# Environment wrapper for custom tasks
class NexusEnv:
    """NEXUS environment wrapper for RL training."""
    
    def __init__(self, task_type: str = "coding"):
        self.task_type = task_type
        self.state_dim = 128  # Embedding dimension
        self.action_dim = 50  # Number of available tools/actions
        self.current_task = None
        self.step_count = 0
        self.max_steps = 50
    
    def reset(self):
        self.step_count = 0
        self.current_task = self._generate_task()
        return self._encode_state()
    
    def step(self, action: int):
        """Execute action and return next state, reward, done, info."""
        self.step_count += 1
        
        # Simulate tool execution
        reward = self._execute_action(action)
        done = self.step_count >= self.max_steps
        
        state = self._encode_state()
        return self._encode_state(), self._compute_reward(), done, {}
    
    def _generate_task(self):
        """Generate a coding task."""
        tasks = [
            "Create a Python class with CRUD operations",
            "Implement a REST API endpoint",
            "Write unit tests for a function",
            "Refactor code to use async/await",
            "Add type hints to a module",
            "Fix a bug in the code",
            "Optimize a slow query",
            "Add logging to a function"
        ]
        return random.choice(tasks)
    
    def _encode_state(self):
        """Encode current state as embedding."""
        # Simple encoding for demo
        return np.random.randn(128).astype(np.float32)
    
    def _execute_action(self, action: int) -> float:
        """Execute action and return reward."""
        self.step_count += 1
        # Simulate reward based on action quality
        return np.random.uniform(-0.1, 1.0)
    
    def _compute_reward(self) -> float:
        return np.random.uniform(0, 1.0)
    
    def _encode_state(self):
        return np.random.randn(128).astype(np.float32)

async def main():
    """Run training with NEXUS environment."""
    config = TrainingConfig(
        algorithm="SAC",
        total_timesteps=100000,
        eval_freq=5000,
        save_freq=20000,
        log_freq=1000,
        seed=42
    )
    
    trainer = RLTrainer(config)
    env = NexusEnv("coding")
    trainer.setup(lambda: env, state_dim=128, action_dim=50, continuous=False)
    
    # Train
    await trainer.train(total_timesteps=50000)
    
    # Save final model
    trainer.save_checkpoint("training/models/final_model.pt")
    
    # Save metrics
    with open("training/metrics/training_metrics.json", "w") as f:
        json.dump({
            k: v.tolist() if isinstance(v, np.ndarray) else v 
            for k, v in trainer.metrics.items()
        }, f, indent=2)
    
    logger.info("Training complete!")

if __name__ == "__main__":
    asyncio.run(main())