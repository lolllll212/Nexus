"""
Nexus Physics Engine

Core physics simulation capabilities:
- Classical mechanics (Hamiltonian/Lagrangian)
- Symplectic integrators
- Rigid body dynamics
- Differentiable physics
- Quantum mechanics (basic)
- Statistical mechanics
"""

from nexus.physics.classical import (
    ClassicalMechanics,
    HamiltonianSystem,
    LagrangianSystem,
    State,
    harmonic_oscillator,
)
from nexus.physics.differentiable import DifferentiablePhysics, DiffSim
from nexus.physics.integrators import (
    IntegratorFactory,
    LeapfrogIntegrator,
    RungeKutta4,
    RungeKutta45,
    SymplecticIntegrator,
    VerletIntegrator,
)
from nexus.physics.rigid_body import Contact, RigidBody, RigidBodySystem

__all__ = [
    "ClassicalMechanics",
    "HamiltonianSystem",
    "LagrangianSystem",
    "harmonic_oscillator",
    "State",
    "SymplecticIntegrator",
    "VerletIntegrator",
    "LeapfrogIntegrator",
    "RungeKutta4",
    "RungeKutta45",
    "IntegratorFactory",
    "RigidBody",
    "RigidBodySystem",
    "Contact",
    "DifferentiablePhysics",
    "DiffSim",
    "QuantumSystem",
    "Hamiltonian",
    "StateVector",
    "StatisticalMechanics",
    "Ensemble",
    "PartitionFunction",
]

__version__ = "1.0.0"
