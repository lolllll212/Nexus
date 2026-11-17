"""
Differentiable Physics Engine

Physics simulations with gradients for optimization and learning:
- Forward simulation with autodiff
- Inverse dynamics
- Trajectory optimization
- System identification
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

try:
    import jax
    import jax.numpy as jnp
    from jax import grad, jacobian, hessian, vmap, jit, value_and_grad
    from jax import lax
    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class DiffSimState:
    """Differentiable simulation state."""
    q: np.ndarray  # Positions
    v: np.ndarray  # Velocities
    t: float = 0.0


@dataclass
class DiffSimResult:
    """Result of differentiable simulation."""
    trajectory: List[Tuple[np.ndarray, np.ndarray]]  # (q, v) at each step
    final_state: Tuple[np.ndarray, np.ndarray]
    gradients: Optional[Dict[str, np.ndarray]] = None
    energy: Optional[np.ndarray] = None


class DiffSim:
    """
    Differentiable physics simulator.
    
    Supports:
    - Forward simulation with gradients
    - Inverse dynamics (state -> forces)
    - Trajectory optimization
    - System identification
    """
    
    def __init__(self, 
                 system: Callable,
                 dt: float = 0.01,
                 integrator: str = "leapfrog",
                 differentiable: bool = True):
        """
        Args:
            system: Function (q, v) -> (acceleration, forces)
            dt: Time step
            integrator: Integration method
            differentiable: Whether to enable gradients
        """
        self.system = system
        self.dt = dt
        self.integrator_name = integrator
        self.differentiable = differentiable and JAX_AVAILABLE
        
        if self.differentiable:
            self._compile_jax_functions()
    
    def _compile_jax_functions(self):
        """Pre-compile JAX functions for performance."""
        import jax
        
        @jax.jit
        def system_jax(q, v):
            return self.system(q, v)
        
        self.system_jax = system_jax
        
        if self.integrator_name == "leapfrog":
            @jax.jit
            def step(q, v, dt):
                # Leapfrog step
                a, _ = self.system_jax(q, v)
                v_half = v + 0.5 * dt * a
                q_new = q + dt * v_half
                a_new, _ = self.system_jax(q_new, v_half)
                v_new = v_half + 0.5 * dt * a_new
                return q_new, v_new
            self.step_jax = step_fn
        elif self.integrator_name == "rk4":
            @jax.jit
            def step(q, v, dt):
                k1_q, k1_v = self.system_jax(q, v)
                k2_q, k2_v = self.system_jax(q + 0.5*dt*k1_q, v + 0.5*dt*k1_v)
                k3_q, k3_v = self.system_jax(q + 0.5*dt*k2_q, v + 0.5*dt*k2_v)
                k4_q, k4_v = self.system_jax(q + dt*k3_q, v + dt*k3_v)
                
                q_new = q + dt/6 * (k1_q[0] + 2*k2_q[0] + 2*k3_q[0] + k4_q[0])
                v_new = v + dt/6 * (k1_v[0] + 2*k2_v[0] + 2*k3_v[0] + k4_v[0])
                return q_new, v_new
            self.step_jax = step_fn
        else:
            self.step_jax = None
    
    def simulate(self, q0: np.ndarray, v0: np.ndarray, 
                 steps: int, dt: float = None) -> DiffSimResult:
        """Forward simulation."""
        dt = dt or self.dt
        
        if self.differentiable and self.step_jax is not None:
            return self._simulate_jax(q0, v0, steps, dt)
        else:
            return self._simulate_numpy(q0, v0, steps, dt)
    
    def _simulate_jax(self, q0: np.ndarray, v0: np.ndarray, 
                      steps: int, dt: float) -> DiffSimResult:
        """JAX-accelerated differentiable simulation."""
        import jax
        import jax.numpy as jnp
        
        q = jnp.array(q0)
        v = jnp.array(v0)
        dt = jnp.array(dt)
        
        trajectory = [(np.array(q0), np.array(v0))]
        
        for i in range(steps):
            q, v = self.step_jax(q, v, dt)
            trajectory.append((np.array(q), np.array(v)))
        
        return DiffSimResult(
            trajectory=trajectory,
            final_state=(np.array(q), np.array(v))
        )
    
    def _simulate_numpy(self, q0: np.ndarray, v0: np.ndarray, 
                        steps: int, dt: float) -> DiffSimResult:
        """NumPy fallback simulation."""
        q = q0.copy()
        v = v0.copy()
        trajectory = [(q0.copy(), v0.copy())]
        
        for i in range(steps):
            # Leapfrog integration
            a, _ = self.system(q, v)
            v += 0.5 * dt * a
            q += dt * v
            a_new, _ = self.system(q, v)
            v += 0.5 * dt * a_new
            
            trajectory.append((q.copy(), v.copy()))
        
        return DiffSimResult(
            trajectory=trajectory,
            final_state=(q, v)
        )
    
    def compute_loss(self, trajectory: List[Tuple[np.ndarray, np.ndarray]], 
                     target: np.ndarray, loss_fn: Callable = None) -> float:
        """Compute loss between trajectory and target."""
        if loss_fn is None:
            # MSE on final position
            q_final = trajectory[-1][0]
            return np.mean((q_final - target)**2)
        return loss_fn(trajectory, target)
    
    def optimize_trajectory(self, q0: np.ndarray, v0: np.ndarray,
                            target: np.ndarray, steps: int, dt: float,
                            lr: float = 0.01, iterations: int = 100,
                            loss_fn: Callable = None) -> DiffSimResult:
        """Optimize initial conditions to hit target."""
        if not self.differentiable:
            raise ValueError("Differentiable simulation requires JAX")
        
        import jax
        import jax.numpy as jnp
        from jax import grad, jit
        
        target_jax = jnp.array(target)
        q0_jax = jnp.array(q0)
        v0_jax = jnp.array(v0)
        dt_jax = jnp.array(self.dt)
        
        @jit
        def loss_fn(q0, v0):
            trajectory = []
            q, v = q0, v0
            for _ in range(steps):
                a = self.system_jax(q, v)[0]
                v = v + 0.5 * dt_jax * a
                q = q + dt_jax * v
                a = self.system_jax(q, v)[0]
                v = v + 0.5 * dt_jax * a
                trajectory.append((q, v))
            
            q_final = trajectory[-1][0]
            loss = jnp.mean((q_final - target_jax) ** 2)
            return loss, trajectory
        
        # Optimization loop
        q_opt, v_opt = q0_jax, v0_jax
        opt_state = None
        
        try:
            import optax
            optimizer = optax.adam(learning_rate=lr)
            opt_state = optimizer.init((q_opt, v_opt))
            
            @jit
            def opt_step(q, v, opt_state):
                loss, grads = jax.value_and_grad(loss_fn, argnums=(0,1))(q, v)
                updates, opt_state = optimizer.update(grads, opt_state, (q, v))
                q_new, v_new = optax.apply_updates((q, v), updates)
                return q_new, v_new, opt_state, loss
            
            for i in range(iterations):
                q_opt, v_opt, opt_state, loss = opt_step(q_opt, v_opt, opt_state)
                if i % 20 == 0:
                    logger.info(f"Iteration {i}: loss = {loss:.6f}")
        
        except ImportError:
            # Simple gradient descent
            for i in range(iterations):
                loss, grads = jax.value_and_grad(loss_fn, argnums=(0,1))(q_opt, v0)
                q_opt = q_opt - lr * grads[0]
                v_opt = v_opt - lr * grads[1]
                if i % 20 == 0:
                    logger.info(f"Iteration {i}: loss = {loss:.6f}")
        
        # Final trajectory
        return self.simulate(np.array(q_opt), np.array(v_opt), steps, dt)
    
    def inverse_dynamics(self, q: np.ndarray, v: np.ndarray, a: np.ndarray) -> np.ndarray:
        """Compute forces/torques required for given acceleration."""
        # Inverse dynamics: τ = M(q)a + C(q, q̇)q̇ + G(q)
        if JAX_AVAILABLE:
            import jax
            # Compute mass matrix via hessian of kinetic energy
            M = jax.hessian(lambda q: 0.5 * v @ v)(q)  # Simplified
            return M @ a
        # Numerical fallback
        M = np.eye(len(q))
        return M @ a
    
    def system_identification(self, trajectories: List[Tuple[np.ndarray, np.ndarray]], 
                              param_names: List[str]) -> Dict[str, float]:
        """Identify system parameters from trajectory data."""
        # Placeholder for system identification
        # Would use gradient-based optimization to fit parameters
        return {name: 1.0 for name in param_names}


class DifferentiablePhysics:
    """
    High-level differentiable physics engine.
    
    Combines simulation, optimization, and learning.
    """
    
    def __init__(self):
        self.simulators: Dict[str, DiffSim] = {}
    
    def add_system(self, name: str, system: Callable, dt: float = 0.01, **kwargs):
        """Add a differentiable physics system."""
        self.simulators[name] = DiffSim(system, dt, **kwargs)
    
    def simulate(self, name: str, q0: np.ndarray, v0: np.ndarray, 
                 steps: int, dt: float = None) -> DiffSimResult:
        """Run simulation."""
        return self.simulators[name].simulate(q0, v0, steps, dt)
    
    def optimize(self, name: str, q0: np.ndarray, v0: np.ndarray,
                 target: np.ndarray, steps: int, dt: float = None,
                 **kwargs) -> DiffSimResult:
        """Optimize trajectory to reach target."""
        return self.simulators[name].optimize_trajectory(
            q0, v0, target, steps, dt or self.simulators[name].dt, **kwargs
        )
    
    def inverse_dynamics(self, name: str, q: np.ndarray, v: np.ndarray, 
                         a: np.ndarray) -> np.ndarray:
        """Compute required forces."""
        return self.simulators[name].inverse_dynamics(q, v, a)
    
    def identify_system(self, name: str, trajectories: List[Tuple], 
                        param_names: List[str]) -> Dict[str, float]:
        """Identify system parameters."""
        return self.simulators[name].system_identification(trajectories, param_names)


# Example systems
def mass_spring_damper(k: float = 1.0, c: float = 0.1, m: float = 1.0):
    """Mass-spring-damper system: m*x'' + c*x' + k*x = F"""
    def system(q, v):
        a = -k/m * q - c/m * v
        return np.array([a]), np.array([0.0])
    return system


def double_pendulum_system(l1: float = 1.0, l2: float = 1.0, 
                           m1: float = 1.0, m2: float = 1.0, g: float = 9.81):
    """Double pendulum equations of motion."""
    def system(q, v):
        th1, th2 = q
        w1, w2 = v
        
        # Equations of motion for double pendulum
        # Simplified
        denom = 1 + np.sin(q[0] - q[1])**2
        a1 = (g/l1) * np.sin(q[0]) - (g/l2) * np.sin(q[1]) * np.cos(q[0] - q[1])
        a2 = (g/l2) * np.sin(q[1]) + (g/l1) * np.sin(q[0]) * np.cos(q[0] - q[1])
        
        return np.array([a1, a2]), np.array([0.0, 0.0])
    
    return system