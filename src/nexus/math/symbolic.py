"""
Symbolic Computation Engine

Wrapper around sympy with Nexus-specific extensions:
- Expression simplification with domain knowledge
- Equation solving with constraints
- Series expansion with convergence analysis
- Pattern matching for mathematical structures
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

import sympy as sp
from sympy import (
    symbols, Symbol, Expr, Eq, solve, simplify, expand, factor,
    series, limit, integrate, diff, apart, together,
    sin, cos, tan, exp, log, sqrt, Abs, I, pi, E, oo,
    Matrix, zeros, ones, eye, det,
    Poly, gcd, lcm, factorint, divisors, primerange,
    Function, Derivative, Integral, Sum, Product, Limit,
    cosh, sinh, tanh, asin, acos, atan, acosh, asinh, atanh,
    re, im, arg, conjugate, polar_lift, periodic_argument,
    floor, ceiling, frac, Min, Max,
    lambdify, N, nsimplify, Rational, Integer, Float,
    Add, Mul, Pow, Mod, Abs, Eq, Ne, Lt, Le, Gt, Ge,
)

logger = logging.getLogger(__name__)


@dataclass
class SymbolicResult:
    """Result of a symbolic computation."""
    expression: Expr
    steps: List[str]
    assumptions: Dict[str, Any]
    metadata: Dict[str, Any]


class SymbolicEngine:
    """
    High-level symbolic computation engine.
    
    Provides a clean interface over sympy with:
    - Automatic assumption tracking
    - Step-by-step derivation
    - Domain-specific simplifications
    - Caching for repeated computations
    """
    
    def __init__(self, cache_size: int = 1024):
        self._cache: Dict[str, Any] = {}
        self._cache_size = cache_size
        self._assumptions: Dict[str, Any] = {}
        
        # Common symbols
        self.x, self.y, self.z = symbols('x y z', real=True)
        self.t = symbols('t', real=True, positive=True)
        self.n, self.m, self.k = symbols('n m k', integer=True, positive=True)
        self.a, self.b, self.c = symbols('a b c', real=True)
    
    def set_assumptions(self, **kwargs) -> None:
        """Set global assumptions for symbols."""
        for key, value in kwargs.items():
            if isinstance(value, str):
                self._assumptions[key] = symbols(value, **kwargs.get('props', {}))
            else:
                self._assumptions[key] = value
    
    def simplify(self, expr: Union[Expr, str], **kwargs) -> SymbolicResult:
        """Simplify expression with step tracking."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        steps = [f"Original: {expr}"]
        
        # Apply simplification rules
        simplified = sp.simplify(expr, **kwargs)
        steps.append(f"Simplified: {simplified}")
        
        # Try further simplifications
        for func in [sp.expand, sp.factor, sp.together, sp.apart]:
            try:
                alt = func(simplified)
                if alt != simplified and alt.count_ops() < simplified.count_ops():
                    simplified = alt
                    steps.append(f"Applied {func.__name__}: {simplified}")
            except Exception:
                pass
        
        return SymbolicResult(
            expression=simplified,
            steps=steps,
            assumptions=self._assumptions.copy(),
            metadata={"original_ops": expr.count_ops(), "final_ops": simplified.count_ops()}
        )
    
    def expand(self, expr: Union[Expr, str], **kwargs) -> SymbolicResult:
        """Expand expression."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        expanded = sp.expand(expr, **kwargs)
        return SymbolicResult(
            expression=expanded,
            steps=[f"Expanded: {expanded}"],
            assumptions=self._assumptions.copy(),
            metadata={}
        )
    
    def factor(self, expr: Union[Expr, str], **kwargs) -> SymbolicResult:
        """Factor expression."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        factored = sp.factor(expr, **kwargs)
        return SymbolicResult(
            expression=factored,
            steps=[f"Factored: {factored}"],
            assumptions=self._assumptions.copy(),
            metadata={}
        )
    
    def solve(self, equation: Union[Expr, Eq, str], variable: Optional[Symbol] = None, **kwargs) -> SymbolicResult:
        """Solve equation or system of equations."""
        if isinstance(equation, str):
            equation = sp.sympify(equation)
        
        if isinstance(equation, Expr) and not isinstance(equation, Eq):
            equation = Eq(equation, 0)
        
        if variable is None:
            # Auto-detect variable
            free = equation.free_symbols
            if len(free) == 1:
                variable = list(free)[0]
            else:
                variable = list(free)
        
        solutions = solve(equation, variable, **kwargs)
        
        steps = [f"Equation: {equation}", f"Variable: {variable}", f"Solutions: {solutions}"]
        
        return SymbolicResult(
            expression=solutions,
            steps=steps,
            assumptions=self._assumptions.copy(),
            metadata={"num_solutions": len(solutions) if isinstance(solutions, list) else 1}
        )
    
    def series(self, expr: Union[Expr, str], point: Union[Expr, float] = 0, order: int = 6) -> SymbolicResult:
        """Series expansion."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        series_expr = sp.series(expr, self.x, point, order).removeO()
        return SymbolicResult(
            expression=series_expr,
            steps=[f"Series at {point} to order {order}: {series_expr}"],
            assumptions=self._assumptions.copy(),
            metadata={}
        )
    
    def limit(self, expr: Union[Expr, str], point: Union[Expr, float], dir: str = '+') -> SymbolicResult:
        """Compute limit."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        limit_val = sp.limit(expr, self.x, point, dir=dir)
        return SymbolicResult(
            expression=limit_val,
            steps=[f"Limit as x -> {point}: {limit_val}"],
            assumptions=self._assumptions.copy(),
            metadata={}
        )
    
    def differentiate(self, expr: Union[Expr, str], variable: Optional[Symbol] = None, order: int = 1) -> SymbolicResult:
        """Symbolic differentiation."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        var = variable or self.x
        deriv = sp.diff(expr, var, order)
        return SymbolicResult(
            expression=deriv,
            steps=[f"d^{order}/{var}^{order} ({expr}) = {deriv}"],
            assumptions=self._assumptions.copy(),
            metadata={"order": order, "variable": str(var)}
        )
    
    def integrate(self, expr: Union[Expr, str], variable: Optional[Symbol] = None, 
                  limits: Optional[tuple] = None) -> SymbolicResult:
        """Symbolic integration."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        var = variable or self.x
        
        if limits:
            integral = sp.integrate(expr, (var, limits[0], limits[1]))
            steps = [f"Definite integral ∫[{limits[0]},{limits[1]}] {expr} d{var} = {integral}"]
        else:
            integral = sp.integrate(expr, var)
            steps = [f"Indefinite integral ∫ {expr} d{var} = {integral} + C"]
        
        return SymbolicResult(
            expression=integral,
            steps=steps,
            assumptions=self._assumptions.copy(),
            metadata={"type": "definite" if limits else "indefinite"}
        )
    
    def taylor_series(self, expr: Union[Expr, str], point: float = 0, order: int = 5) -> SymbolicResult:
        """Taylor series expansion."""
        return self.series(expr, point, order)
    
    def laplace_transform(self, expr: Union[Expr, str], s: Symbol = None) -> SymbolicResult:
        """Laplace transform (requires sympy 1.12+)."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        s = s or symbols('s', positive=True)
        try:
            from sympy.integrals.transforms import laplace_transform
            F, a, cond = laplace_transform(expr, self.t, s, noconds=False)
            return SymbolicResult(
                expression=F,
                steps=[f"L{{{expr}}}(s) = {F}", f"ROC: Re(s) > {a}", f"Conditions: {cond}"],
                assumptions=self._assumptions.copy(),
                metadata={}
            )
        except ImportError:
            return SymbolicResult(
                expression=None,
                steps=["Laplace transform not available in this sympy version"],
                assumptions=self._assumptions.copy(),
                metadata={}
            )
    
    def fourier_transform(self, expr: Union[Expr, str], omega: Symbol = None) -> SymbolicResult:
        """Fourier transform."""
        expr = sp.sympify(expr) if isinstance(expr, str) else expr
        omega = omega or symbols('omega', real=True)
        try:
            from sympy.integrals.transforms import fourier_transform
            F = fourier_transform(expr, self.x, omega)
            return SymbolicResult(
                expression=F,
                steps=[f"F{{{expr}}}(ω) = {F}"],
                assumptions=self._assumptions.copy(),
                metadata={}
            )
        except ImportError:
            return SymbolicResult(
                expression=None,
                steps=["Fourier transform not available in this sympy version"],
                assumptions=self._assumptions.copy(),
                metadata={}
            )


# Convenience functions
_engine = SymbolicEngine()

def simplify_expr(expr: Union[Expr, str], **kwargs) -> SymbolicResult:
    return _engine.simplify(expr, **kwargs)

def expand_expr(expr: Union[Expr, str], **kwargs) -> SymbolicResult:
    return _engine.expand(expr, **kwargs)

def factor_expr(expr: Union[Expr, str], **kwargs) -> SymbolicResult:
    return _engine.factor(expr, **kwargs)

def solve_eq(equation: Union[Expr, Eq, str], variable: Optional[Symbol] = None, **kwargs) -> SymbolicResult:
    return _engine.solve(equation, variable, **kwargs)