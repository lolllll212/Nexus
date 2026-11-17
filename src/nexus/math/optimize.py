"""
Optimization Engine

Unified interface for optimization algorithms:
- Gradient-based (GD, SGD, Adam, BFGS, L-BFGS)
- Derivative-free (Nelder-Mead, Powell, COBYLA)
- Global optimization (differential evolution, basinhopping)
- Constrained optimization
- Multi-objective optimization
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np
import numpy.linalg as la

try:
    import jax
    import jax.numpy as jnp
    from jax import grad, value_and_grad
    from jax.scipy import optimize as jopt
    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False

try:
    from scipy import optimize
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False

logger = logging.getLogger(__name__)


class OptimizerType(Enum):
    """Supported optimization algorithms."""
    # Gradient-based
    GD = "gd"           # Gradient descent
    SGD = "sgd"         # Stochastic gradient descent
    ADAM = "adam"       # Adam
    BFGS = "bfgs"       # BFGS quasi-Newton
    LBFGS = "lbfgs"     # Limited-memory BFGS
    NEWTON_CG = "newton-cg"  # Newton conjugate gradient
    TRUST_NCG = "trust-ncg"  # Trust region Newton-CG
    TRUST_KRYLOV = "trust-krylov"
    TRUST_EXACT = "trust-exact"
    
    # Derivative-free
    NELDER_MEAD = "nelder-mead"
    POWELL = "powell"
    COBYLA = "cobyla"
    DIRECT = "direct"
    
    # Global
    DIFFERENTIAL_EVOLUTION = "differential_evolution"
    BASINHOPPING = "basinhopping"
    SHGO = "shgo"
    DUAL_ANNEALING = "dual_annealing"
    
    # Constrained
    SLSQP = "slsqp"
    TRUST_CONSTR = "trust-constr"
    
    # Multi-objective
    NSGA2 = "nsga2"
    MOEA_D = "moea_d"


@dataclass
class OptimizationResult:
    """Result of optimization."""
    x: np.ndarray              # Optimal parameters
    fun: float                 # Optimal function value
    success: bool              # Whether optimization converged
    message: str               # Termination message
    nfev: int                  # Number of function evaluations
    njev: int = 0              # Number of Jacobian evaluations
    nhev: int = 0              # Number of Hessian evaluations
    nit: int = 0               # Number of iterations
    hess_inv: Any = None       # Inverse Hessian (if available)
    constraints: Any = None    # Constraint information
    metadata: Dict = None      # Additional metadata


class Optimizer:
    """
    Unified optimization interface.
    
    Automatically selects best algorithm based on problem structure:
    - Gradient available -> use gradient-based
    - No gradient, smooth -> derivative-free local
    - Non-convex, many local minima -> global
    - Constraints -> constrained methods
    """
    
    def __init__(self, default_method: str = "auto"):
        self.default_method = default_method
        self._callback = None
    
    def minimize(self, 
                 func: Callable,
                 x0: np.ndarray,
                 method: Optional[str] = None,
                 bounds: Optional[List[Tuple[float, float]]] = None,
                 constraints: Optional[List[Dict]] = None,
                 gradient: Optional[Callable] = None,
                 hessian: Optional[Callable] = None,
                 options: Optional[Dict] = None,
                 callback: Optional[Callable] = None) -> OptimizationResult:
        """
        Minimize a scalar function.
        
        Args:
            func: Objective function f(x) -> float
            x0: Initial guess
            method: Optimization algorithm (auto-select if None)
            bounds: Variable bounds [(min, max), ...]
            constraints: List of constraint dicts {'type': 'eq'/'ineq', 'fun': callable}
            gradient: Gradient function (optional, auto-computed if available)
            hessian: Hessian function (optional)
            options: Algorithm-specific options
            callback: Called after each iteration: callback(x)
        """
        x0 = np.asarray(x0, dtype=np.float64)
        method = method or self.default_method
        
        # Auto-select method based on problem structure
        if method == "auto":
            method = self._select_method(func, x0, bounds, constraints, gradient)
        
        # Prepare gradient/hessian
        if gradient is None and SCIPY_AVAILABLE:
            gradient = self._auto_gradient(func)
        
        if hessian is None and SCIPY_AVAILABLE:
            hessian = self._auto_hessian(func)
        
        # Dispatch to appropriate optimizer
        if SCIPY_AVAILABLE:
            return self._minimize_scipy(func, x0, method, bounds, constraints, 
                                        gradient, hessian, options, callback)
        elif JAX_AVAILABLE:
            return self._minimize_jax(func, x0, method, bounds, constraints, options, callback)
        else:
            return self._minimize_numpy(func, x0, bounds, constraints, options, callback)
    
    def _select_method(self, func: Callable, x0: np.ndarray, 
                       bounds: Optional[List], constraints: Optional[List],
                       gradient: Optional[Callable]) -> str:
        """Auto-select optimization method."""
        n = len(x0)
        
        # Constrained problems
        if constraints:
            if bounds:
                return "trust-constr"  # Best for constrained with bounds
            return "slsqp"
        
        # Bound-constrained
        if bounds:
            if gradient:
                return "lbfgs-b"
            return "tnc"
        
        # Unconstrained
        if gradient:
            if n > 1000:
                return "lbfgs"  # Scalable
            return "bfgs"
        
        # No gradient
        if n <= 10:
            return "nelder-mead"
        return "powell"
    
    def _auto_gradient(self, func: Callable) -> Callable:
        """Automatically compute gradient using best available method."""
        if JAX_AVAILABLE:
            import jax
            return jax.grad(func)
        elif SCIPY_AVAILABLE:
            return lambda x: optimize.approx_fprime(func, x, 1e-8)
        else:
            # Finite differences
            def grad(x):
                h = 1e-8
                grad = np.zeros_like(x)
                for i in range(len(x)):
                    x_plus = x.copy()
                    x_minus = x.copy()
                    x_plus[i] += h
                    x_minus[i] -= h
                    grad[i] = (func(x_plus) - func(x_minus)) / (2 * h)
                return grad
            return grad
    
    def _auto_hessian(self, func: Callable) -> Callable:
        """Automatically compute Hessian."""
        if JAX_AVAILABLE:
            import jax
            return jax.hessian(func)
        return None
    
    def _minimize_scipy(self, func, x0, method, bounds, constraints, 
                        gradient, hessian, options, callback) -> OptimizationResult:
        """Use SciPy's minimize."""
        opts = options or {}
        
        # Map method names
        method_map = {
            "gd": "CG",
            "sgd": "SGD",  # Not directly in scipy
            "adam": "Adam",  # Not directly
            "bfgs": "BFGS",
            "lbfgs": "L-BFGS-B",
            "newton-cg": "Newton-CG",
            "trust-ncg": "trust-ncg",
            "trust-krylov": "trust-krylov",
            "trust-exact": "trust-exact",
            "nelder-mead": "Nelder-Mead",
            "powell": "Powell",
            "cobyla": "COBYLA",
            "direct": "DIRECT",
            "differential_evolution": "differential_evolution",
            "basinhopping": "basinhopping",
            "shgo": "shgo",
            "dual_annealing": "dual_annealing",
            "slsqp": "SLSQP",
            "trust-constr": "trust-constr",
            "lbfgs-b": "L-BFGS-B",
            "tnc": "TNC",
        }
        
        scipy_method = method_map.get(method.lower(), method)
        
        # Handle special methods
        if method.lower() == "differential_evolution":
            result = optimize.differential_evolution(
                func, bounds, constraints=constraints, **opts
            )
        elif method.lower() == "basinhopping":
            result = optimize.basinhopping(func, x0, **opts)
        else:
            result = optimize.minimize(
                func, x0, method=scipy_method,
                bounds=bounds,
                constraints=constraints,
                jac=gradient,
                hess=hessian,
                options=opts,
                callback=callback
            )
        
        return OptimizationResult(
            x=result.x,
            fun=result.fun,
            success=result.success,
            message=result.message,
            nfev=result.nfev,
            njev=getattr(result, 'njev', 0),
            nhev=getattr(result, 'nhev', 0),
            nit=result.nit,
            hess_inv=getattr(result, 'hess_inv', None),
            metadata=dict(result) if hasattr(result, '__dict__') else {}
        )
    
    def _minimize_jax(self, func, x0, method, bounds, constraints, options, callback):
        """Use JAX-based optimizers."""
        if not JAX_AVAILABLE:
            raise RuntimeError("JAX not available")
        
        import jax
        import jax.numpy as jnp
        from jax import grad, value_and_grad
        
        x0 = jnp.array(x0)
        
        # Convert func to JAX-compatible
        @jax.jit
        def jax_func(x):
            return func(x)
        
        # Use optax if available
        try:
            import optax
            
            # Select optimizer
            if method in ("adam", "adamw"):
                optimizer = optax.adamw(learning_rate=options.get('lr', 1e-3))
            elif method == "sgd":
                optimizer = optax.sgd(learning_rate=options.get('lr', 0.01))
            elif method == "rmsprop":
                optimizer = optax.rmsprop(learning_rate=options.get('lr', 1e-3))
            else:
                optimizer = optax.adam(learning_rate=options.get('lr', 1e-3))
            
            # Initialize
            params = x0
            opt_state = optimizer.init(params)
            
            @jax.jit
            def step(params, opt_state):
                loss, grads = jax.value_and_grad(jax_func)(params)
                updates, opt_state = optimizer.update(grads, opt_state, params)
                params = optax.apply_updates(params, updates)
                return params, opt_state, loss
            
            max_iter = options.get('maxiter', 1000)
            for i in range(max_iter):
                params, opt_state, loss = step(params, opt_state)
                if callback:
                    callback(np.array(params))
            
            return OptimizationResult(
                x=np.array(params),
                fun=float(loss),
                success=True,
                message="JAX optimization completed",
                nfev=max_iter,
                nit=max_iter
            )
            
        except ImportError:
            # Fallback to simple gradient descent
            pass
        
        # Simple gradient descent fallback
        lr = options.get('lr', 0.01)
        max_iter = options.get('maxiter', 1000)
        tol = options.get('tol', 1e-6)
        
        x = x0
        for i in range(max_iter):
            val, g = jax.value_and_grad(jax_func)(x)
            x = x - lr * g
            if callback:
                callback(np.array(x))
            if jnp.linalg.norm(g) < tol:
                break
        
        return OptimizationResult(
            x=np.array(x),
            fun=float(val),
            success=True,
            message="JAX gradient descent converged",
            nfev=i,
            nit=i
        )
    
    def _minimize_numpy(self, func, x0, bounds, constraints, options, callback):
        """Pure numpy fallback."""
        # Simple gradient descent
        x = x0.copy()
        lr = options.get('lr', 0.01) if options else 0.01
        max_iter = options.get('maxiter', 1000) if options else 1000
        tol = options.get('tol', 1e-6) if options else 1e-6
        
        def finite_diff_grad(x):
            h = 1e-8
            grad = np.zeros_like(x)
            for i in range(len(x)):
                x_plus = x.copy()
                x_minus = x.copy()
                x_plus[i] += h
                x_minus[i] -= h
                grad[i] = (func(x_plus) - func(x_minus)) / (2 * h)
            return grad
        
        for i in range(max_iter):
            g = finite_diff_grad(x)
            x = x - lr * g
            if callback:
                callback(x)
            if la.norm(g) < tol:
                break
        
        return OptimizationResult(
            x=x,
            fun=func(x),
            success=True,
            message="Numpy gradient descent converged",
            nfev=i,
            nit=i
        )


class MultiObjectiveOptimizer:
    """Multi-objective optimization."""
    
    def __init__(self):
        pass
    
    def optimize(self, objectives: List[Callable], x0: np.ndarray,
                 method: str = "nsga2", **kwargs) -> Dict:
        """Pareto optimization."""
        # Placeholder for multi-objective optimization
        # Would integrate with pymoo or similar
        pass


# Convenience functions
_optimizer = Optimizer()

def minimize(func: Callable, x0: np.ndarray, method: str = "auto", 
             bounds: Optional[List] = None, constraints: Optional[List] = None,
             **kwargs) -> OptimizationResult:
    return _optimizer.minimize(func, x0, method, bounds, constraints, **kwargs)

def root_find(func: Callable, x0: Union[float, np.ndarray], 
              method: str = "hybr") -> OptimizationResult:
    """Find roots of function."""
    if SCIPY_AVAILABLE:
        result = optimize.root(func, x0, method=method)
        return OptimizationResult(
            x=result.x,
            fun=np.linalg.norm(func(result.x)),
            success=result.success,
            message=result.message,
            nfev=result.nfev
        )
    # Newton-Raphson fallback
    x = np.asarray(x0)
    for i in range(100):
        f = func(x)
        if np.all(np.abs(f) < 1e-8):
            return OptimizationResult(x=x, fun=0, success=True, message="Converged", nfev=i, nit=i)
        # Approximate Jacobian
        J = np.zeros((len(x), len(x)))
        h = 1e-8
        for j in range(len(x)):
            x_plus = x.copy()
            x_minus = x.copy()
            x_plus[j] += h
            x_minus[j] -= h
            J[:, j] = (func(x_plus) - func(x_minus)) / (2 * h)
        try:
            x = x - la.solve(J, f)
        except la.LinAlgError:
            break
    return OptimizationResult(x=x, fun=np.linalg.norm(func(x)), success=False, message="Max iterations", nfev=100)