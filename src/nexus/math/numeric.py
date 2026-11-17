"""
Numeric Computation Engine

High-performance numeric computation using numpy/jax:
- Integration (quadrature, Monte Carlo)
- Differentiation (finite differences, autodiff)
- Optimization (gradient descent, Newton, BFGS)
- Linear algebra (eigenvalues, SVD, QR)
- Statistics & probability
- Signal processing (FFT, filtering)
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
    from jax import grad, jacobian, hessian, vmap, jit
    from jax.scipy import optimize as jopt
    from jax.scipy import integrate as jintegrate
    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False
    jnp = np
    jit = lambda x: x
    grad = lambda f: lambda x: None
    jacobian = lambda f: lambda x: None
    hessian = lambda f: lambda x: None
    vmap = lambda f: f
    jopt = None
    jintegrate = None

try:
    from scipy import integrate, optimize, linalg, signal, stats, special
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class NumericResult:
    """Result of a numeric computation."""
    value: Any
    error: Optional[float] = None
    iterations: int = 0
    converged: bool = True
    metadata: Dict[str, Any] = None


class NumericEngine:
    """
    High-performance numeric computation engine.
    
    Supports multiple backends (numpy, jax, scipy) with automatic selection.
    """
    
    def __init__(self, backend: str = "auto", precision: str = "float64"):
        self.precision = precision
        self.backend = self._select_backend(backend)
        self.dtype = np.float64 if precision == "float64" else np.float32
        
        if self.backend == "jax" and JAX_AVAILABLE:
            jax.config.update("jax_enable_x64", precision == "float64")
    
    def _select_backend(self, backend: str) -> str:
        if backend != "auto":
            return backend
        if JAX_AVAILABLE:
            return "jax"
        elif SCIPY_AVAILABLE:
            return "scipy"
        return "numpy"
    
    # --- Integration ---
    def integrate(self, func: Callable, a: float, b: float, 
                  method: str = "quad", **kwargs) -> NumericResult:
        """Numerical integration."""
        if self.backend == "jax" and JAX_AVAILABLE:
            # JAX doesn't have direct quad, use scipy via callback
            pass
        
        if SCIPY_AVAILABLE:
            if method == "quad":
                result, error = integrate.quad(func, a, b, **kwargs)
            elif method == "simpson":
                x = np.linspace(a, b, kwargs.get('N', 1000))
                y = np.array([func(xi) for xi in x])
                result = integrate.simpson(y, x)
                error = None
            elif method == "trapz":
                x = np.linspace(a, b, kwargs.get('N', 1000))
                y = np.array([func(xi) for xi in x])
                result = np.trapz(y, x)
                error = None
            elif method == "romberg":
                result = integrate.romberg(func, a, b, **kwargs)
                error = None
            elif method == "monte_carlo":
                N = kwargs.get('N', 100000)
                xs = np.random.uniform(a, b, N)
                result = (b - a) * np.mean([func(xi) for xi in xs])
                error = (b - a) * np.std([func(xi) for xi in xs]) / np.sqrt(N)
            else:
                raise ValueError(f"Unknown method: {method}")
        else:
            # Simple trapezoidal rule fallback
            N = kwargs.get('N', 10000)
            x = np.linspace(a, b, N)
            y = np.array([func(xi) for xi in x])
            result = np.trapz(y, x)
            error = None
        
        return NumericResult(value=result, error=error, converged=True)
    
    def integrate_multi(self, func: Callable, limits: List[Tuple[float, float]], 
                        method: str = "nquad", **kwargs) -> NumericResult:
        """Multi-dimensional integration."""
        if SCIPY_AVAILABLE and method == "nquad":
            result, error = integrate.nquad(func, limits, **kwargs)
        else:
            # Monte Carlo fallback
            N = kwargs.get('N', 100000)
            dim = len(limits)
            samples = np.random.uniform(
                [l[0] for l in limits], [l[1] for l in limits], (N, dim)
            )
            vals = np.array([func(*sample) for sample in samples])
            volume = np.prod([l[1] - l[0] for l in limits])
            result = volume * np.mean(vals)
            error = volume * np.std(vals) / np.sqrt(N)
        
        return NumericResult(value=result, error=error)
    
    # --- Differentiation ---
    def differentiate(self, func: Callable, x: Union[float, np.ndarray], 
                      order: int = 1, method: str = "autodiff") -> NumericResult:
        """Numerical differentiation."""
        x = np.asarray(x, dtype=self.dtype)
        
        if method == "autodiff" and JAX_AVAILABLE and self.backend == "jax":
            if order == 1:
                grad_fn = jax.grad(func)
                result = grad_fn(x)
            elif order == 2:
                hess_fn = jax.hessian(func)
                result = hess_fn(x)
            else:
                raise ValueError("JAX autodiff supports order 1 or 2")
        elif method == "finite_diff":
            h = 1e-8 if self.dtype == np.float64 else 1e-4
            if order == 1:
                result = (func(x + h) - func(x - h)) / (2 * h)
            elif order == 2:
                result = (func(x + h) - 2 * func(x) + func(x - h)) / (h**2)
            else:
                raise ValueError("Finite diff supports order 1 or 2")
        else:
            # Complex step differentiation (high accuracy)
            h = 1e-100
            result = np.imag(func(x + h * 1j)) / h
        
        return NumericResult(value=result, converged=True)
    
    def gradient(self, func: Callable, x: np.ndarray) -> NumericResult:
        """Compute gradient."""
        return self.differentiate(func, x, order=1)
    
    def jacobian(self, func: Callable, x: np.ndarray) -> NumericResult:
        """Compute Jacobian matrix."""
        if JAX_AVAILABLE and self.backend == "jax":
            jac_fn = jax.jacobian(func)
            result = jac_fn(x)
        elif SCIPY_AVAILABLE:
            result = optimize.approx_fprime(func, x)
        else:
            n = len(x)
            m = len(func(x)) if hasattr(func(x), '__len__') else 1
            result = np.zeros((m, n))
            h = 1e-8
            for i in range(n):
                x_plus = x.copy()
                x_minus = x.copy()
                x_plus[i] += 1e-8
                x_minus[i] -= 1e-8
                result[:, i] = (func(x_plus) - func(x_minus)) / (2 * h)
        return NumericResult(value=result)
    
    def hessian(self, func: Callable, x: np.ndarray) -> NumericResult:
        """Compute Hessian matrix."""
        if JAX_AVAILABLE and self.backend == "jax":
            hess_fn = jax.hessian(func)
            result = hess_fn(x)
        else:
            # Finite difference of gradient
            n = len(x)
            h = 1e-4
            result = np.zeros((n, n))
            grad = self.gradient(func, x).value
            for i in range(n):
                x_plus = x.copy()
                x_minus = x.copy()
                x_plus[i] += h
                x_minus[i] -= h
                grad_plus = self.gradient(func, x_plus).value
                grad_minus = self.gradient(func, x_minus).value
                result[:, i] = (grad_plus - grad_minus) / (2 * h)
        return NumericResult(value=result)
    
    # --- Optimization ---
    def minimize(self, func: Callable, x0: np.ndarray, 
                 method: str = "BFGS", bounds: Optional[List[Tuple]] = None,
                 constraints: Optional[List] = None, **kwargs) -> NumericResult:
        """Function minimization."""
        x0 = np.asarray(x0, dtype=self.dtype)
        
        if SCIPY_AVAILABLE:
            result = optimize.minimize(
                func, x0, method=method, bounds=bounds,
                constraints=constraints, **kwargs
            )
            return NumericResult(
                value=result.x,
                error=result.fun,
                iterations=result.nit,
                converged=result.success,
                metadata={"message": result.message, "hess_inv": getattr(result, 'hess_inv', None)}
            )
        elif JAX_AVAILABLE and self.backend == "jax":
            if jopt is not None:
                result = jopt.minimize(func, x0, method=method, **kwargs)
                return NumericResult(
                    value=result.x,
                    error=result.fun,
                    iterations=result.iterations,
                    converged=result.success
                )
        
        # Simple gradient descent fallback
        x = x0.copy()
        lr = kwargs.get('lr', 0.01)
        max_iter = kwargs.get('max_iter', 1000)
        tol = kwargs.get('tol', 1e-6)
        
        for i in range(max_iter):
            grad_result = self.gradient(func, x)
            grad = grad_result.value
            x_new = x - lr * grad
            if la.norm(x_new - x) < tol:
                return NumericResult(value=x_new, converged=True, iterations=i)
            x = x_new
        
        return NumericResult(value=x, converged=False, iterations=max_iter)
    
    def root_find(self, func: Callable, x0: Union[float, np.ndarray], 
                  method: str = "hybr") -> NumericResult:
        """Find roots of function."""
        x0 = np.asarray(x0, dtype=self.dtype)
        
        if SCIPY_AVAILABLE:
            result = optimize.root(func, x0, method=method)
            return NumericResult(
                value=result.x,
                converged=result.success,
                iterations=result.nfev,
                metadata={"message": result.message}
            )
        
        # Newton-Raphson fallback
        x = x0.copy()
        for i in range(100):
            f = func(x)
            if np.all(np.abs(f) < 1e-8):
                return NumericResult(value=x, converged=True, iterations=i)
            J = self.jacobian(func, x).value
            try:
                x = x - la.solve(J, f)
            except la.LinAlgError:
                break
        return NumericResult(value=x, converged=False, iterations=100)
    
    # --- Linear Algebra ---
    def eig(self, A: np.ndarray) -> NumericResult:
        """Eigenvalues and eigenvectors."""
        A = np.asarray(A, dtype=self.dtype)
        eigvals, eigvecs = la.eig(A)
        return NumericResult(value={"eigenvalues": eigvals, "eigenvectors": eigvecs})
    
    def eigvals(self, A: np.ndarray) -> NumericResult:
        """Eigenvalues only."""
        A = np.asarray(A, dtype=self.dtype)
        return NumericResult(value=la.eigvals(A))
    
    def svd(self, A: np.ndarray, full_matrices: bool = True) -> NumericResult:
        """Singular Value Decomposition."""
        A = np.asarray(A, dtype=self.dtype)
        U, s, Vh = la.svd(A, full_matrices=full_matrices)
        return NumericResult(value={"U": U, "s": s, "Vh": Vh})
    
    def qr(self, A: np.ndarray, mode: str = "reduced") -> NumericResult:
        """QR decomposition."""
        A = np.asarray(A, dtype=self.dtype)
        Q, R = la.qr(A, mode=mode)
        return NumericResult(value={"Q": Q, "R": R})
    
    def cholesky(self, A: np.ndarray) -> NumericResult:
        """Cholesky decomposition."""
        A = np.asarray(A, dtype=self.dtype)
        L = la.cholesky(A)
        return NumericResult(value=L)
    
    def solve(self, A: np.ndarray, b: np.ndarray) -> NumericResult:
        """Solve linear system Ax = b."""
        A = np.asarray(A, dtype=self.dtype)
        b = np.asarray(b, dtype=self.dtype)
        x = la.solve(A, b)
        return NumericResult(value=x)
    
    def lstsq(self, A: np.ndarray, b: np.ndarray) -> NumericResult:
        """Least squares solution."""
        A = np.asarray(A, dtype=self.dtype)
        b = np.asarray(b, dtype=self.dtype)
        x, residuals, rank, s = la.lstsq(A, b)
        return NumericResult(value=x, metadata={"residuals": residuals, "rank": rank, "singular_values": s})
    
    # --- Special Functions ---
    def fft(self, x: np.ndarray) -> NumericResult:
        """Fast Fourier Transform."""
        return NumericResult(value=np.fft.fft(x))
    
    def ifft(self, X: np.ndarray) -> NumericResult:
        """Inverse FFT."""
        return NumericResult(value=np.fft.ifft(X))
    
    def convolve(self, a: np.ndarray, b: np.ndarray, mode: str = "full") -> NumericResult:
        """Convolution."""
        return NumericResult(value=np.convolve(a, b, mode=mode))
    
    # --- Statistics ---
    def mean(self, x: np.ndarray, axis: Optional[int] = None) -> NumericResult:
        return NumericResult(value=np.mean(x, axis=axis))
    
    def std(self, x: np.ndarray, axis: Optional[int] = None, ddof: int = 1) -> NumericResult:
        return NumericResult(value=np.std(x, axis=axis, ddof=ddof))
    
    def cov(self, x: np.ndarray, y: Optional[np.ndarray] = None) -> NumericResult:
        return NumericResult(value=np.cov(x, y))
    
    def corrcoef(self, x: np.ndarray, y: Optional[np.ndarray] = None) -> NumericResult:
        return NumericResult(value=np.corrcoef(x, y))


# Convenience functions
_engine = NumericEngine()

def integrate_num(func: Callable, a: float, b: float, method: str = "quad", **kwargs) -> NumericResult:
    return _engine.integrate(func, a, b, method, **kwargs)

def differentiate(func: Callable, x: Union[float, np.ndarray], order: int = 1, **kwargs) -> NumericResult:
    return _engine.differentiate(func, x, order, **kwargs)

def optimize_func(func: Callable, x0: np.ndarray, method: str = "BFGS", **kwargs) -> NumericResult:
    return _engine.minimize(func, x0, method, **kwargs)

def root_find(func: Callable, x0: Union[float, np.ndarray], method: str = "hybr") -> NumericResult:
    return _engine.root_find(func, x0, method)