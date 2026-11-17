"""
Nexus Math Engine

Core mathematical capabilities:
- Symbolic computation (sympy)
- Numeric computation (numpy/jax)
- Geometric algebra (clifford)
- Theorem proving (lean4 integration)
- Automatic differentiation
- Optimization
"""

from nexus.math.symbolic import SymbolicEngine, simplify_expr, expand_expr, factor_expr, solve_eq
from nexus.math.numeric import NumericEngine, integrate_num, differentiate, optimize_func
from nexus.math.geometry import GeometricAlgebra, Multivector
from nexus.math.theorems import TheoremProver, prove, verify
from nexus.math.autodiff import AutoDiff, grad, jacobian, hessian, vmap
from nexus.math.optimize import Optimizer, minimize, root_find

__all__ = [
    "SymbolicEngine",
    "NumericEngine",
    "GeometricAlgebra",
    "TheoremProver",
    "AutoDiff",
    "Optimizer",
    "simplify_expr",
    "expand_expr",
    "factor_expr",
    "solve_eq",
    "integrate_num",
    "differentiate",
    "optimize_func",
    "prove",
    "verify",
    "grad",
    "jacobian",
    "hessian",
    "vmap",
    "minimize",
    "root_find",
]

__version__ = "1.0.0"