"""
Symplectic and Numerical Integrators

Structure-preserving integrators for Hamiltonian systems:
- Symplectic Euler
- Verlet / Velocity Verlet
- Leapfrog
- Runge-Kutta (RK4, RK45)
- Symplectic Runge-Kutta
- Adaptive step-size
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

try:
    import jax
    import jax.numpy as jnp
    from jax import grad, jit, vmap
    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class IntegrationState:
    """State for integration."""
    t: float
    q: np.ndarray
    p: np.ndarray
    energy: Optional[float] = None


class Integrator(ABC):
    """Base class for numerical integrators."""
    
    def __init__(self, system: Callable, dt: float):
        self.system = system  # Returns (dq/dt, dp/dt) given (q, p)
        self.dt = dt
    
    @abstractmethod
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        """Single integration step."""
        pass
    
    def integrate(self, initial: np.ndarray, t0: float, steps: int) -> List[np.ndarray]:
        """Integrate trajectory."""
        trajectory = [initial.copy()]
        state = initial.copy()
        t = 0.0
        
        for _ in range(steps):
            state = self.step(state, t)
            trajectory.append(state.copy())
            t += self.dt
        
        return trajectory


class SymplecticIntegrator(Integrator):
    """Base class for symplectic integrators."""
    
    def __init__(self, system: Callable, dt: float):
        super().__init__(system, dt)
        self.order = 1


class SymplecticEuler(SymplecticIntegrator):
    """Symplectic (semi-implicit) Euler method.
    
    Order 1, symplectic, first-order accurate.
    """
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        n = len(state) // 2
        q = state[:n]
        p = state[n:]
        
        # p_{n+1} = p_n - dt * dV/dq(q_n)
        # q_{n+1} = q_n + dt * dT/dp(p_{n+1})
        
        dq, dp = self.system(q, p)
        p_new = p + self.dt * dp
        dq_new, _ = self.system(q + self.dt * dq, p_new)
        q_new = q + self.dt * dq_new
        
        return np.concatenate([q_new, p_new])


class VerletIntegrator(SymplecticIntegrator):
    """Velocity Verlet / Leapfrog method.
    
    Order 2, symplectic, time-reversible.
    """
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        n = len(state) // 2
        q = state[:n]
        p = state[n:]
        dt = self.dt
        
        # p_{1/2} = p_n + (dt/2) * F(q_n)
        # q_{n+1} = q_n + dt * v_{1/2}
        # p_{n+1} = p_{1/2} + (dt/2) * F(q_{n+1})
        
        # Compute force at q
        _, dp = self.system(q, p)
        force = dp  # dp/dt = -dV/dq = F
        
        # Half-step momentum
        p_half = p + 0.5 * dt * force
        
        # Full-step position
        q_new = q + dt * self.system(q, p_half)[0]  # dq/dt = dT/dp
        
        # Force at new position
        _, dp_new = self.system(q_new, p)
        force_new = dp_new
        
        # Second half-step momentum
        p_new = p_half + 0.5 * dt * force_new
        
        return np.concatenate([q_new, p_new])


class LeapfrogIntegrator(SymplecticIntegrator):
    """Leapfrog / Kick-Drift-Kick integrator.
    
    Equivalent to velocity Verlet for separable Hamiltonians.
    """
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        n = len(state) // 2
        q = state[:n]
        p = state[n:]
        dt = self.dt
        
        # Kick
        _, dp = self.system(q, p)
        p = p + 0.5 * dt * dp
        
        # Drift
        dq, _ = self.system(q, p)
        q = q + dt * dq
        
        # Kick
        _, dp = self.system(q, p)
        p = p + 0.5 * dt * dp
        
        return np.concatenate([q, p])


class RungeKutta4(Integrator):
    """Classic RK4 - 4th order, not symplectic."""
    
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        dt = self.dt
        
        def f(s):
            return self.system(s[:len(s)//2], s[len(s)//2])
        
        k1 = f(state)
        k2 = f(state + 0.5 * dt * k1)
        k3 = f(state + 0.5 * dt * k2)
        k4 = f(state + dt * k3)
        
        return state + dt / 6.0 * (k1 + 2*k2 + 2*k3 + k4)


class RungeKutta45(Integrator):
    """RK45 with adaptive step size (Dormand-Prince)."""
    
    def __init__(self, system: Callable, dt: float, tol: float = 1e-6):
        super().__init__(system, dt)
        self.tol = tol
        self.min_dt = 1e-6
        self.max_dt = 1.0
    
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        dt = self.dt
        
        def f(s):
            return self.system(s[:len(s)//2], s[len(s)//2])
        
        # Dormand-Prince coefficients
        a = np.array([0, 1/5, 3/10, 4/5, 8/9, 1, 1, 7/8])
        b = np.array([
            [0, 0, 0, 0, 0, 0, 0],
            [1/5, 0, 0, 0, 0, 0, 0],
            [3/40, 9/40, 0, 0, 0, 0, 0],
            [44/45, -56/15, 32/9, 0, 0, 0, 0],
            [19372/6561, -25360/2187, 64448/6561, -212/729, 0, 0, 0],
            [9017/3168, -355/33, 46732/5247, 49/176, -5103/18656, 0, 0],
            [35/384, 0, 500/1113, 125/192, -2187/6784, 11/84, 0]
        ])
        
        c = np.array([35/384, 0, 500/1113, 125/192, -2187/6784, 11/84, 0])
        c_star = np.array([5179/57600, 0, 7571/16695, 393/640, -92097/339200, 187/2100, 1/40])
        
        k = np.zeros((7, len(state)))
        k[0] = f(state)
        
        for i in range(1, 7):
            sum_bk = np.zeros_like(state)
            for j in range(i):
                sum_bk += b[i, j] * k[j]
            k[i] = f(state + dt * sum_bk)
        
        # 5th order solution
        y5 = state + dt * np.sum(c[:, None] * k, axis=0)
        # 4th order solution
        y4 = state + dt * np.sum(c_star[:, None] * k, axis=0)
        
        # Error estimate
        error = la.norm(y5 - y4)
        
        # Adaptive step size
        if error > self.tol:
            dt = max(0.9 * dt * (self.tol / error)**0.2, self.min_dt)
            return self.step(state, t)  # Retry with smaller dt
        elif error < self.tol / 10:
            dt = min(1.1 * dt * (self.tol / error)**0.2, self.max_dt)
        
        self.dt = dt
        return y5


class SymplecticRungeKutta(Integrator):
    """Symplectic Runge-Kutta methods (Gauss-Legendre)."""
    
    def __init__(self, system: Callable, dt: float, stages: int = 2):
        super().__init__(system, dt)
        self.stages = stages
        
        # Gauss-Legendre coefficients for s stages
        if stages == 1:
            # Implicit midpoint
            self.A = np.array([[0.5]])
            self.b = np.array([1.0])
            self.c = np.array([0.5])
        elif stages == 2:
            # Gauss-Legendre 2 (order 4)
            sqrt3 = np.sqrt(3)
            self.A = np.array([
                [0.25, 0.25 - sqrt3/6],
                [0.25 + sqrt3/6, 0.25]
            ])
            self.b = np.array([0.5, 0.5])
            self.c = np.array([0.5 - sqrt3/6, 0.5 + sqrt3/6])
        elif stages == 3:
            # Gauss-Legendre 3 (order 6)
            sqrt15 = np.sqrt(15)
            self.A = np.array([
                [5/36, 2/9 - sqrt15/15, 5/36 - sqrt15/30],
                [5/36 + sqrt15/24, 2/9, 5/36 - sqrt15/24],
                [5/36 + sqrt15/30, 2/9 + sqrt15/15, 5/36]
            ])
            self.b = np.array([5/18, 4/9, 5/18])
            self.c = np.array([0.5 - sqrt15/10, 0.5, 0.5 + sqrt15/10])
        else:
            raise ValueError("Only 1, 2, or 3 stages supported")
    
    def step(self, state: np.ndarray, t: float) -> np.ndarray:
        n = len(state) // 2
        q = state[:n]
        p = state[n:]
        dt = self.dt
        s = self.stages
        
        # Implicit stages - solve using fixed-point iteration
        k_q = np.zeros((s, n))
        k_p = np.zeros((s, n))
        
        # Initial guess
        for i in range(s):
            k_q[i] = self.system(q, p)[0]
            k_p[i] = self.system(q, p)[1]
        
        # Fixed-point iteration
        for _ in range(10):
            for i in range(s):
                sum_a_q = np.sum(self.A[i, :i] * k_q[:i])
                sum_a_p = np.sum(self.A[i, :i] * k_p[:i])
                
                q_i = q + dt * sum_a_q
                p_i = p + dt * sum_a_p
                
                dq, dp = self.system(q_i, p_i)
                k_q[i] = dq
                k_p[i] = dp
        
        # Update
        q_new = q + dt * np.sum(self.b[:, None] * k_q, axis=0)
        p_new = p + dt * np.sum(self.b[:, None] * k_p, axis=0)
        
        return np.concatenate([q_new, p_new])


class IntegratorFactory:
    """Factory for creating integrators."""
    
    @staticmethod
    def create(integrator_type: str, system: Callable, dt: float, **kwargs) -> Integrator:
        integrators = {
            "symplectic_euler": SymplecticEuler,
            "verlet": VerletIntegrator,
            "leapfrog": LeapfrogIntegrator,
            "rk4": RungeKutta4,
            "rk45": RungeKutta45,
            "symplectic_rk": SymplecticRungeKutta,
        }
        
        if integrator_type not in integrators:
            raise ValueError(f"Unknown integrator: {integrator_type}")
        
        return integrators[integrator_type](system, dt, **kwargs)


# Convenience functions
def integrate_trajectory(system: Callable, initial: np.ndarray, 
                         dt: float, steps: int, 
                         method: str = "leapfrog") -> List[np.ndarray]:
    """Integrate a trajectory."""
    integrator = IntegratorFactory.create(method, system, dt)
    return integrator.integrate(initial, 0.0, steps)


def energy_error(system: Callable, trajectory: List[np.ndarray]) -> np.ndarray:
    """Compute energy error along trajectory."""
    energies = []
    for state in trajectory:
        n = len(state) // 2
        q, p = state[:n], state[n:]
        # Energy would be computed from Hamiltonian
        energies.append(0.0)  # Placeholder
    return np.array(energies)


def symplectic_error(system: Callable, trajectory: List[np.ndarray], dt: float) -> float:
    """Compute symplectic area preservation error."""
    if len(trajectory) < 2:
        return 0.0
    
    # Compute symplectic 2-form preservation
    # ω = dq ∧ dp should be preserved
    errors = []
    for i in range(len(trajectory) - 1):
        s1 = trajectory[i]
        s2 = trajectory[i + 1]
        n = len(s1) // 2
        
        dq = s2[:n] - s1[:n]
        dp = s2[n:] - s1[n:]
        
        # Symplectic area
        area = np.dot(dq, dp)
        errors.append(abs(area))
    
    return np.mean(errors)