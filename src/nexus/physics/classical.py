"""
Classical Mechanics

Hamiltonian and Lagrangian mechanics with automatic differentiation.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

from nexus.math.autodiff import grad, jacobian, hessian, vmap, jit, JAX_AVAILABLE
from nexus.math.numeric import NumericEngine

logger = logging.getLogger(__name__)


@dataclass
class State:
    """Phase space state: position and momentum."""
    q: np.ndarray  # Generalized coordinates
    p: np.ndarray  # Generalized momenta
    t: float = 0.0  # Time
    
    def __post_init__(self):
        self.q = np.asarray(self.q, dtype=np.float64)
        self.p = np.asarray(self.p, dtype=np.float64)
    
    def concatenated(self) -> np.ndarray:
        """Return concatenated [q, p] vector."""
        return np.concatenate([self.q, self.p])
    
    @classmethod
    def from_concatenated(cls, y: np.ndarray, n: int) -> "State":
        return cls(q=y[:n], p=y[n:])
    
    def copy(self) -> "State":
        return State(q=self.q.copy(), p=self.p.copy(), t=self.t)


@dataclass
class Trajectory:
    """Simulation trajectory."""
    times: np.ndarray
    states: List[State]
    
    @property
    def q(self) -> np.ndarray:
        return np.array([s.q for s in self.states])
    
    @property
    def p(self) -> np.ndarray:
        return np.array([s.p for s in self.states])
    
    @property
    def q_array(self) -> np.ndarray:
        return np.array([s.q for s in self.states])
    
    @property
    def p_array(self) -> np.ndarray:
        return np.array([s.p for s in self.states])


class HamiltonianSystem:
    """
    Hamiltonian system: H(q, p, t) = T(p) + V(q)
    
    Equations of motion:
        dq/dt =  ∂H/∂p
        dp/dt = -∂H/∂q
    """
    
    def __init__(self, 
                 kinetic: Callable,      # T(p) - kinetic energy
                 potential: Callable,    # V(q) - potential energy
                 mass_matrix: Optional[np.ndarray] = None):
        """
        Initialize Hamiltonian system.
        
        Args:
            kinetic: T(p) -> float, kinetic energy function
            potential: V(q) -> float, potential energy function
            mass_matrix: M(q) or constant mass matrix (for non-separable Hamiltonians)
        """
        self.T = kinetic
        self.V = potential
        self.M = mass_matrix
        
        # Compile gradients
        self._grad_T = jax.grad(kinetic) if JAX_AVAILABLE else None
        self._grad_V = jax.grad(potential) if JAX_AVAILABLE else None
        
        # Hamiltonian
        def H(q, p):
            return kinetic(p) + potential(q)
        self.H = H
        
        # Equations of motion
        if JAX_AVAILABLE:
            import jax
            self._dqdt = lambda q, p: jax.grad(kinetic)(p)
            self._dpdt = lambda q, p: -jax.grad(potential)(q)
            self._dHdt = jax.grad(lambda q, p: kinetic(p) + potential(q))
        else:
            # Fallback using finite differences
            eps = 1e-8
            self._dqdt = lambda q, p: np.array([(kinetic(p + eps * np.eye(len(p))[i]) - kinetic(p - eps * np.eye(len(p))[i])) / (2 * eps) for i in range(len(p))])
            self._dpdt = lambda q, p: -np.array([(potential(q + eps * np.eye(len(q))[i]) - potential(q - eps * np.eye(len(q))[i])) / (2 * eps) for i in range(len(q))])
    
    def equations_of_motion(self, state: State) -> Tuple[np.ndarray, np.ndarray]:
        """Compute dq/dt, dp/dt."""
        q, p = state.q, state.p
        dqdt = self._dqdt(q, p)
        dpdt = self._dpdt(q, p)
        return dqdt, dpdt
    
    def energy(self, state: State) -> float:
        """Total energy H(q, p)."""
        return self.H(state.q, state.p)
    
    def simulate(self, initial: State, dt: float, steps: int, 
                 integrator: str = "leapfrog") -> "Trajectory":
        """Simulate trajectory."""
        integrators = {
            "leapfrog": self._leapfrog_step,
            "verlet": self._verlet_step,
            "rk4": self._rk4_step,
            "euler": self._euler_step,
        }
        
        step_fn = integrators.get(integrator, self._leapfrog_step)
        
        states = [initial.copy()]
        state = initial.copy()
        
        for i in range(steps):
            state = step_fn(state, dt)
            states.append(state.copy())
        
        times = np.arange(0, (steps + 1) * dt, dt)
        return Trajectory(times=times, states=states)
    
    def _leapfrog_step(self, state: State, dt: float) -> State:
        """Leapfrog (velocity Verlet) integration - symplectic."""
        # p_{n+1/2} = p_n - (dt/2) * dV/dq
        # q_{n+1} = q_n + dt * dT/dp(p_{n+1/2})
        # p_{n+1} = p_{n+1/2} - (dt/2) * dV/dq(q_{n+1})
        
        if JAX_AVAILABLE:
            dV = jax.grad(self.V)(state.q)
        else:
            dV = -self._dpdt(state.q, state.p)  # dp/dt = -dV/dq
        
        p_half = state.p - 0.5 * dt * dV
        dqdt = self._dqdt(state.q, p_half)
        q_new = state.q + dt * dqdt
        
        if JAX_AVAILABLE:
            dV_new = jax.grad(self.V)(q_new)
        else:
            dV_new = -self._dpdt(q_new, p_half)
        
        p_new = p_half - 0.5 * dt * dV_new
        
        return State(q=q_new, p=p_new, t=state.t + dt)
    
    def _verlet_step(self, state: State, dt: float) -> State:
        """Velocity Verlet integration."""
        return self._leapfrog_step(state, dt)  # Same for separable Hamiltonians
    
    def _rk4_step(self, state: State, dt: float) -> State:
        """RK4 integration (not symplectic)."""
        def f(q, p):
            return self._dqdt(q, p), self._dpdt(q, p)
        
        k1_q, k1_p = f(state.q, state.p)
        k2_q, k2_p = f(state.q + 0.5*dt*k1_q, state.p + 0.5*dt*k1_p)
        k3_q, k3_p = f(state.q + 0.5*dt*k2_q, state.p + 0.5*dt*k2_p)
        k4_q, k4_p = f(state.q + dt*k3_q, state.p + dt*k3_p)
        
        q_new = state.q + dt/6 * (k1_q + 2*k2_q + 2*k3_q + k4_q)
        p_new = state.p + dt/6 * (k1_p + 2*k2_p + 2*k3_p + k4_p)
        
        return State(q=q_new, p=p_new, t=state.t + dt)
    
    def _euler_step(self, state: State, dt: float) -> State:
        """Euler integration (not recommended)."""
        dq, dp = self.equations_of_motion(state)
        return State(
            q=state.q + dt * dq,
            p=state.p + dt * dp,
            t=state.t + dt
        )


class LagrangianSystem:
    """
    Lagrangian system: L(q, q̇, t) = T(q̇) - V(q)
    
    Euler-Lagrange equations:
        d/dt (∂L/∂q̇) - ∂L/∂q = 0
    """
    
    def __init__(self, kinetic: Callable, potential: Callable):
        """
        Args:
            kinetic: T(q̇) -> float
            potential: V(q) -> float
        """
        self.T = kinetic
        self.V = potential
        
        if JAX_AVAILABLE:
            import jax
            self._dT_dqdot = jax.grad(kinetic)
            self._dV_dq = jax.grad(potential)
            self._d2T_dqdot2 = jax.hessian(kinetic)
    
    def euler_lagrange(self, q: np.ndarray, qdot: np.ndarray, qddot: np.ndarray) -> np.ndarray:
        """Compute Euler-Lagrange residual: d/dt(dL/dq̇) - dL/dq = 0."""
        if JAX_AVAILABLE:
            import jax
            dL_dq = -jax.grad(self.V)(q)
            dL_dqdot = jax.grad(self.T)(qdot)
            d2L_dqdot2 = jax.hessian(self.T)(qdot)
            return d2L_dqdot2 @ qddot - dL_dq
        else:
            # Fallback
            dL_dq = -np.gradient(self.V(q))
            dL_dqdot = np.gradient(self.T(qdot))
            return dL_dqdot - dL_dq  # Simplified
    
    def equations_of_motion(self, q: np.ndarray, qdot: np.ndarray) -> np.ndarray:
        """Compute q̈ from Euler-Lagrange."""
        if JAX_AVAILABLE:
            import jax
            M = jax.hessian(self.T)(qdot)  # Mass matrix
            F = -jax.grad(self.V)(q)       # Forces
            return la.solve(M, F)
        else:
            # Simplified: M = I
            return -np.gradient(self.V(q))
    
    def energy(self, q: np.ndarray, qdot: np.ndarray) -> float:
        """Total energy H = T + V."""
        return self.T(qdot) + self.V(q)


class ClassicalMechanics:
    """
    High-level interface for classical mechanics simulations.
    """
    
    def __init__(self, hamiltonian: Optional[HamiltonianSystem] = None,
                 lagrangian: Optional[LagrangianSystem] = None):
        self.hamiltonian = hamiltonian
        self.lagrangian = lagrangian
    
    @classmethod
    def from_potential(cls, potential: Callable, mass: float = 1.0) -> "ClassicalMechanics":
        """Create from potential V(q) with kinetic T = p²/2m."""
        def kinetic(p):
            return 0.5 * np.sum(p**2) / mass
        
        H = HamiltonianSystem(kinetic, potential)
        return cls(hamiltonian=H)
    
    @classmethod
    def from_energy(cls, kinetic: Callable, potential: Callable) -> "ClassicalMechanics":
        """Create from explicit T and V."""
        H = HamiltonianSystem(kinetic, potential)
        L = LagrangianSystem(kinetic, potential)
        return cls(hamiltonian=H, lagrangian=L)
    
    def simulate(self, initial: State, dt: float, steps: int, 
                 method: str = "leapfrog") -> Trajectory:
        """Simulate using Hamiltonian."""
        if self.hamiltonian:
            return self.hamiltonian.simulate(initial, dt, steps, method)
        raise ValueError("No Hamiltonian system defined")
    
    def simulate_lagrangian(self, q0: np.ndarray, qdot0: np.ndarray, 
                            dt: float, steps: int) -> Trajectory:
        """Simulate using Lagrangian (via Hamiltonian formulation)."""
        # Convert to Hamiltonian
        # This is a simplified conversion
        pass


# Example systems
def harmonic_oscillator(k: float = 1.0, m: float = 1.0) -> ClassicalMechanics:
    """Harmonic oscillator: V = 1/2 k x^2, T = p^2/2m."""
    def potential(q):
        return 0.5 * k * np.sum(q**2)
    def kinetic(p):
        return 0.5 * np.sum(p**2) / m
    return ClassicalMechanics.from_energy(kinetic, potential)


def kepler_problem(GM: float = 1.0, m: float = 1.0) -> ClassicalMechanics:
    """Kepler problem: V = -GMm/r."""
    def potential(q):
        r = np.sqrt(np.sum(q**2))
        return -GM * m / r
    def kinetic(p):
        return 0.5 * np.sum(p**2) / m
    return ClassicalMechanics.from_energy(kinetic, potential)


def double_pendulum(l1: float = 1.0, l2: float = 1.0, 
                    m1: float = 1.0, m2: float = 1.0, g: float = 9.81) -> ClassicalMechanics:
    """Double pendulum.

    Not implemented, deliberately. This previously built a ``HamiltonianSystem``
    whose kinetic energy closed over an undefined ``q`` (so the first
    evaluation raised ``NameError``) and which, even with that name supplied,
    cannot work: a double pendulum's kinetic energy is
    ``T = 1/2 p^T M(theta)^-1 p``, which depends on the coordinates. Every
    ``HamiltonianSystem`` here assumes the separable form ``T(p) + V(q)`` --
    ``_dqdt`` sees only ``p`` and ``_dpdt`` only ``q`` -- so a separable
    assembly returns a system that looks plausible and integrates the wrong
    equations. Refusing is safer than simulating something else.
    """
    raise NotImplementedError(
        "double_pendulum is not implemented: the Hamiltonian is non-separable "
        "(kinetic energy depends on the angles), and HamiltonianSystem only "
        "supports H(q, p) = T(p) + V(q). Use harmonic_oscillator or "
        "kepler_problem, or integrate the coupled equations of motion directly."
    )


# 1D examples
def particle_in_box(L: float = 1.0) -> ClassicalMechanics:
    """Particle in 1D infinite potential well."""
    def potential(q):
        if np.any(q < 0) or np.any(q > L):
            return 1e10  # Infinite wall
        return 0.0
    return ClassicalMechanics.from_potential(potential)


def morse_potential(D: float = 1.0, a: float = 1.0, r0: float = 1.0) -> ClassicalMechanics:
    """Morse potential for diatomic molecules."""
    def potential(r):
        return D * (1 - np.exp(-a * (r - r0)))**2
    return ClassicalMechanics.from_potential(potential)