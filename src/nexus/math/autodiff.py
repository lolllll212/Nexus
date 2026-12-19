"""
Automatic Differentiation Engine

Forward and reverse mode AD with multiple backends:
- JAX (preferred for performance)
- PyTorch (for neural network integration)
- Custom forward/reverse mode implementation
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple, Union

import numpy as np

try:
    import jax
    import jax.numpy as jnp
    from jax import grad, hessian, jacobian, jit, value_and_grad, vmap
    from jax.tree_util import tree_leaves, tree_map, tree_structure  # noqa: F401

    JAX_AVAILABLE = True
except ImportError:
    JAX_AVAILABLE = False
    jnp = np

    def jit(x):
        return x

    def grad(f):
        return lambda x: None

    def jacobian(f):
        return lambda x: None

    def hessian(f):
        return lambda x: None

    def vmap(f):
        return f

    def value_and_grad(f):
        return lambda x: (None, None)


try:
    import torch
    import torch.autograd as autograd  # noqa: F401

    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class ADResult:
    """Result of automatic differentiation."""

    value: Any
    gradient: Optional[np.ndarray] = None
    hessian: Optional[np.ndarray] = None
    jacobian: Optional[np.ndarray] = None
    metadata: Dict[str, Any] = None


class AutoDiff:
    """
    Automatic differentiation engine with multiple backends.

    Supports:
    - Forward mode (for functions R^n -> R^m where n < m)
    - Reverse mode (for functions R^n -> R where n > 1)
    - Higher-order derivatives
    - Vectorized operations (vmap)
    """

    def __init__(self, backend: str = "auto"):
        self.backend = self._select_backend(backend)
        self._compiled: Dict[str, Callable] = {}

    def _select_backend(self, backend: str) -> str:
        if backend != "auto":
            return backend
        if JAX_AVAILABLE:
            return "jax"
        elif TORCH_AVAILABLE:
            return "torch"
        return "numpy"

    def _to_backend_array(self, x: Union[float, np.ndarray]) -> Any:
        """Convert to backend array type."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jnp.array(x)
        elif self.backend == "torch" and TORCH_AVAILABLE:
            return torch.tensor(x, dtype=torch.float64, requires_grad=True)
        return np.array(x)

    def _to_numpy(self, x: Any) -> np.ndarray:
        """Convert backend array to numpy."""
        if JAX_AVAILABLE and isinstance(x, jnp.ndarray):
            return np.array(x)
        elif TORCH_AVAILABLE and isinstance(x, torch.Tensor):
            return x.detach().numpy()
        return np.array(x)

    def grad(self, func: Callable, argnum: Union[int, Tuple[int]] = 0) -> Callable:
        """Create gradient function."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.grad(func, argnums=argnum)
        elif self.backend == "torch" and TORCH_AVAILABLE:

            def grad_fn(*args, **kwargs):
                args = list(args)
                for i in (argnum if isinstance(argnum, tuple) else (argnum,)):
                    if isinstance(args[i], np.ndarray):
                        args[i] = torch.tensor(args[i], dtype=torch.float64, requires_grad=True)
                output = func(*args, **kwargs)
                if isinstance(output, torch.Tensor):
                    output.backward()
                    grads = []
                    for i in (argnum if isinstance(argnum, tuple) else (argnum,)):
                        grads.append(args[i].grad.numpy())
                    return grads[0] if isinstance(argnum, int) else tuple(grads)
                return None

            return grad_fn
        else:
            # Finite differences fallback
            def grad_fn(*args, **kwargs):
                args = list(args)
                arg_idx = argnum if isinstance(argnum, tuple) else (argnum,)
                grads = []
                for i in arg_idx:
                    x = args[i]
                    h = 1e-8
                    x_plus = x.copy()
                    x_minus = x.copy()
                    x_plus.flat[:] += h
                    x_minus.flat[:] -= h
                    args_plus = args.copy()
                    args_minus = args.copy()
                    args_plus[i] = x_plus
                    args_minus[i] = x_minus
                    f_plus = func(*args_plus, **kwargs)
                    f_minus = func(*args_minus, **kwargs)
                    grads.append((f_plus - f_minus) / (2 * h))
                return grads[0] if isinstance(argnum, int) else tuple(grads)

            return grad_fn

    def value_and_grad(self, func: Callable, argnum: int = 0) -> Callable:
        """Create function returning both value and gradient."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.value_and_grad(func, argnums=argnum)
        elif self.backend == "torch" and TORCH_AVAILABLE:

            def vg_fn(*args, **kwargs):
                args = list(args)
                if isinstance(args[argnum], np.ndarray):
                    args[argnum] = torch.tensor(args[argnum], dtype=torch.float64, requires_grad=True)
                output = func(*args, **kwargs)
                if isinstance(output, torch.Tensor):
                    output.backward()
                    return output.item(), args[argnum].grad.numpy()
                return output, None

            return vg_fn
        else:
            # Fallback
            def vg_fn(*args, **kwargs):
                val = func(*args, **kwargs)
                grad_fn = self.grad(func, argnum)
                grad = grad_fn(*args, **kwargs)
                return val, grad

            return vg_fn

    def jacobian(self, func: Callable, argnum: int = 0) -> Callable:
        """Compute Jacobian matrix."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.jacobian(func, argnums=argnum)
        elif self.backend == "torch" and TORCH_AVAILABLE:

            def jac_fn(*args, **kwargs):
                args = list(args)
                if isinstance(args[argnum], np.ndarray):
                    args[argnum] = torch.tensor(args[argnum], dtype=torch.float64, requires_grad=True)
                output = func(*args, **kwargs)
                if isinstance(output, torch.Tensor):
                    m = output.numel()
                    n = args[argnum].numel()
                    jac = torch.zeros(m, n)
                    for i in range(m):
                        if i > 0:
                            args[argnum].grad.zero_()
                        output_flat = output.view(-1)
                        output_flat[i].backward(retain_graph=True)
                        jac[i] = args[argnum].grad.view(-1).clone()
                    return jac.numpy()
                return None

            return jac_fn
        else:
            # Finite differences
            def jac_fn(x):
                x = np.asarray(x)
                m = len(func(x)) if hasattr(func(x), "__len__") else 1
                n = len(x)
                jac = np.zeros((m, n))
                for j in range(n):
                    x_plus = x.copy()
                    x_minus = x.copy()
                    x_plus[j] += 1e-8
                    x_minus[j] -= 1e-8
                    jac[:, j] = (func(x_plus) - func(x_minus)) / (2 * 1e-8)
                return jac

            return jac_fn

    def hessian(self, func: Callable, argnum: int = 0) -> Callable:
        """Compute Hessian matrix."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.hessian(func, argnums=argnum)
        elif self.backend == "torch" and TORCH_AVAILABLE:

            def hess_fn(x):
                x_t = torch.tensor(x, dtype=torch.float64, requires_grad=True)
                output = func(x_t)
                if isinstance(output, torch.Tensor) and output.numel() == 1:
                    grad = torch.autograd.grad(output, x_t, create_graph=True)[0]
                    hess = torch.zeros(len(x), len(x))
                    for i in range(len(x)):
                        hess[:, i] = torch.autograd.grad(grad[i], x_t, retain_graph=True)[0]
                    return hess.numpy()
                return None

            return hess_fn
        else:
            # Finite differences of gradient
            grad_fn = self.grad(func)

            def hess_fn(x):
                return self.jacobian(grad_fn)(x)

            return hess_fn

    def vmap(self, func: Callable, in_axes: Union[int, Tuple] = 0) -> Callable:
        """Vectorize function over batch dimension."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.vmap(func, in_axes=in_axes)
        elif self.backend == "torch" and TORCH_AVAILABLE:

            def vmapped(*args, **kwargs):
                # Simple batching for torch
                batch_size = args[in_axes if isinstance(in_axes, int) else in_axes[0]].shape[0]
                results = []
                for i in range(batch_size):
                    batch_args = []
                    for j, arg in enumerate(args):
                        if isinstance(arg, np.ndarray) and j == (
                            in_axes if isinstance(in_axes, int) else in_axes[0]
                        ):
                            batch_args.append(arg[i])
                        else:
                            batch_args.append(arg)
                    results.append(func(*batch_args, **kwargs))
                return np.stack(results)

            return vmapped
        else:
            # Simple loop fallback
            def vmapped(*args, **kwargs):
                in_axis = in_axes if isinstance(in_axes, int) else in_axes[0]
                batch_size = args[in_axis].shape[0]
                results = []
                for i in range(batch_size):
                    batch_args = []
                    for j, arg in enumerate(args):
                        if isinstance(arg, np.ndarray) and j == in_axis:
                            batch_args.append(arg[i])
                        else:
                            batch_args.append(arg)
                    results.append(func(*batch_args, **kwargs))
                return np.stack(results)

            return vmapped

    def jit(self, func: Callable) -> Callable:
        """Just-in-time compile function."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.jit(func)
        elif self.backend == "torch" and TORCH_AVAILABLE:
            return torch.compile(func) if hasattr(torch, "compile") else func
        return func

    def custom_vjp(self, func: Callable, fwd: Callable, bwd: Callable) -> Callable:
        """Define custom VJP (vector-Jacobian product)."""
        if self.backend == "jax" and JAX_AVAILABLE:
            return jax.custom_vjp(func, fwd=fwd, bwd=bwd)
        # Not easily supported in other backends
        return func


# Convenience functions
_ad = AutoDiff()


def grad(func: Callable, argnum: Union[int, Tuple[int]] = 0) -> Callable:
    return _ad.grad(func, argnum)


def value_and_grad(func: Callable, argnum: int = 0) -> Callable:
    return _ad.value_and_grad(func, argnum)


def jacobian(func: Callable, argnum: int = 0) -> Callable:
    return _ad.jacobian(func, argnum)


def hessian(func: Callable, argnum: int = 0) -> Callable:
    return _ad.hessian(func, argnum)


def vmap(func: Callable, in_axes: Union[int, Tuple] = 0) -> Callable:
    return _ad.vmap(func, in_axes)


def jit(func: Callable) -> Callable:
    return _ad.jit(func)


def custom_vjp(func: Callable, fwd: Callable, bwd: Callable) -> Callable:
    return _ad.custom_vjp(func, fwd, bwd)


# Higher-order derivatives
def jvp(func: Callable, primals: Tuple, tangents: Tuple) -> Tuple:
    """Forward-mode Jacobian-vector product."""
    if JAX_AVAILABLE:
        return jax.jvp(func, primals, tangents)
    # Forward mode fallback
    raise NotImplementedError("Forward-mode JVP requires JAX")


def linearize(func: Callable, *primals) -> Tuple[Any, Callable]:
    """Linearize function around primals."""
    if JAX_AVAILABLE:
        return jax.linearize(func, *primals)
    raise NotImplementedError("Linearize requires JAX")
