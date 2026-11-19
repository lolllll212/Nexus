"""
Symbolic Reasoning Engine

Symbolic manipulation and reasoning:
- Expression manipulation
- Pattern matching
- Rewrite rules
- Constraint solving
- Program synthesis
- Equation solving
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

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
class RewriteRule:
    """Rewrite rule: pattern -> replacement with optional condition."""
    pattern: Expr
    replacement: Expr
    condition: Optional[Callable] = None
    name: str = ""
    
    def matches(self, expr: Expr) -> bool:
        """Check if expression matches pattern."""
        try:
            match = expr.match(self.pattern)
            if match is None:
                return False
            if self.condition:
                return self.condition(match)
            return True
        except Exception:
            return False
    
    def apply(self, expr: Expr) -> Expr:
        """Apply rewrite rule."""
        return expr.subs(self.pattern, self.replacement)


@dataclass
class ReasoningChain:
    """Chain of reasoning steps."""
    steps: List[Tuple[str, Expr, str]] = field(default_factory=list)  # (rule, result, justification)
    
    def add_step(self, rule: str, expr: Expr, justification: str = ""):
        self.steps.append((rule, expr, justification))
    
    def get_final(self) -> Optional[Expr]:
        return self.steps[-1][1] if self.steps else None
    
    def __str__(self) -> str:
        lines = []
        for i, (rule, expr, just) in enumerate(self.steps):
            lines.append(f"Step {i+1}: {rule}")
            lines.append(f"  → {expr}")
            if just:
                lines.append(f"  ({just})")
        return "\n".join(lines)


class SymbolicReasoner:
    """
    Symbolic reasoning engine with rewrite rules and constraint solving.
    
    Features:
    - Expression manipulation (simplify, expand, factor)
    - Equation solving
    - Pattern matching and rewrite rules
    - Constraint solving
    - Program synthesis (sketching)
    - Induction and recursion
    """
    
    def __init__(self):
        self.rules: List[RewriteRule] = []
        self.variables: Dict[str, Symbol] = {}
        self._build_default_rules()
    
    def _build_default_rules(self):
        """Build default algebraic rewrite rules."""
        x, y, z = symbols('x y z')
        a, b, c = symbols('a b c')
        
        # Basic algebraic rules
        self.add_rule(RewriteRule(
            x + 0, x, name="add_zero"
        ))
        self.add_rule(RewriteRule(
            x * 1, x, name="mul_one"
        ))
        self.add_rule(RewriteRule(
            x * 0, 0, name="mul_zero"
        ))
        self.add_rule(RewriteRule(
            x**0, 1, name="pow_zero"
        ))
        self.add_rule(RewriteRule(
            x**1, x, name="pow_one"
        ))
        
        # Commutativity
        self.add_rule(RewriteRule(
            x + y, y + x, name="add_commute"
        ))
        self.add_rule(RewriteRule(
            x * y, y * x, name="mul_commute"
        ))
        
        # Associativity
        self.add_rule(RewriteRule(
            (x + y) + z, x + (y + z), name="add_assoc"
        ))
        self.add_rule(RewriteRule(
            (x * y) * z, x * (y * z), name="mul_assoc"
        ))
        
        # Distributivity
        self.add_rule(RewriteRule(
            x * (y + z), x*y + x*z, name="distribute"
        ))
        self.add_rule(RewriteRule(
            (x + y) * z, x*z + y*z, name="distribute_rev"
        ))
        
        # Difference of squares
        self.add_rule(RewriteRule(
            x**2 - y**2, (x - y)*(x + y), name="diff_squares"
        ))
        
        # Logarithm rules
        self.add_rule(RewriteRule(
            log(x * y), log(x) + log(y), name="log_mul"
        ))
        self.add_rule(RewriteRule(
            log(x / y), log(x) - log(y), name="log_div"
        ))
        self.add_rule(RewriteRule(
            log(x**y), y * log(x), name="log_pow"
        ))
        
        # Exponential rules
        self.add_rule(RewriteRule(
            exp(x + y), exp(x) * exp(y), name="exp_add"
        ))
        self.add_rule(RewriteRule(
            exp(x - y), exp(x) / exp(y), name="exp_sub"
        ))
        self.add_rule(RewriteRule(
            (x**y)**z, x**(y*z), name="pow_pow"
        ))
        
        # Trigonometric identities
        self.add_rule(RewriteRule(
            sin(x)**2 + cos(x)**2, 1, name="pythagorean"
        ))
        self.add_rule(RewriteRule(
            sin(2*x), 2*sin(x)*cos(x), name="sin_double"
        ))
        self.add_rule(RewriteRule(
            cos(2*x), cos(x)**2 - sin(x)**2, name="cos_double"
        ))
    
    def add_rule(self, rule: RewriteRule):
        """Add a rewrite rule."""
        self.rules.append(rule)
    
    def add_variable(self, name: str, **props) -> Symbol:
        """Create and register a variable."""
        sym = symbols(name, **props)
        self.variables[name] = sym
        return sym
    
    def get_var(self, name: str) -> Symbol:
        """Get or create variable."""
        if name not in self.variables:
            self.variables[name] = symbols(name)
        return self.variables[name]
    
    def parse(self, expr_str: str) -> Expr:
        """Parse expression string."""
        return sp.sympify(expr_str, locals=self.variables)
    
    def simplify(self, expr: Union[Expr, str], max_steps: int = 100) -> ReasoningChain:
        """Simplify expression with step tracking."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        chain = ReasoningChain()
        chain.add_step("Initial", expr, "Original expression")
        
        for step in range(max_steps):
            old_expr = expr
            
            # Try all rules
            applied = False
            for rule in self.rules:
                if rule.matches(expr):
                    expr = rule.apply(expr)
                    chain.add_step(rule.name or "rule", expr, 
                                 f"Applied {rule.name or 'rule'}")
                    applied = True
                    break
            
            if not applied or expr == old_expr:
                break
        
        chain.add_step("Final", expr, "No more rules apply")
        return chain
    
    def solve(self, equation: Union[Expr, Eq, str], 
              variable: Optional[Symbol] = None) -> List[Expr]:
        """Solve equation."""
        if isinstance(equation, str):
            equation = self.parse(equation)
        
        if isinstance(equation, Expr) and not isinstance(equation, Eq):
            equation = Eq(equation, 0)
        
        if variable is None:
            # Auto-detect
            free = equation.free_symbols
            if len(free) == 1:
                variable = list(free)[0]
            else:
                variable = list(free)
        elif isinstance(variable, str):
            variable = sp.Symbol(variable)
        
        # Explicit sp.solve: the module-level `solve()` at the bottom of this
        # file shadows the sympy import, so a bare `solve(...)` resolved to the
        # wrapper, which takes no `dict` kwarg and raised TypeError.
        solutions = sp.solve(equation, variable, dict=True)
        if isinstance(solutions, list):
            return [sol[variable] if isinstance(variable, Symbol) 
                   else {k: sol[k] for k in variable} for sol in solutions]
        return []
    
    def factor(self, expr: Union[Expr, str]) -> ReasoningChain:
        """Factor expression."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        factored = sp.factor(expr)
        chain = ReasoningChain()
        chain.add_step("Factor", factored, f"Factored {expr}")
        return chain
    
    def expand(self, expr: Union[Expr, str]) -> ReasoningChain:
        """Expand expression."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        expanded = sp.expand(expr)
        chain = ReasoningChain()
        chain.add_step("Expand", expanded, f"Expanded {expr}")
        return chain
    
    def differentiate(self, expr: Union[Expr, str], 
                      variable: Optional[Symbol] = None,
                      order: int = 1) -> ReasoningChain:
        """Differentiate expression."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        var = variable or list(expr.free_symbols)[0] if expr.free_symbols else symbols('x')
        deriv = sp.diff(expr, var, order)
        chain = ReasoningChain()
        # Label with the variable actually used: `variable` is None whenever the
        # caller omits it, which rendered the step as "d^1/dNone^1".
        chain.add_step(f"d^{order}/d{var}^{order}", deriv,
                      f"Differentiated {expr} wrt {var}")
        return chain
    
    def integrate(self, expr: Union[Expr, str], 
                  variable: Optional[Symbol] = None,
                  limits: Optional[Tuple] = None) -> ReasoningChain:
        """Integrate expression."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        var = variable or list(expr.free_symbols)[0] if expr.free_symbols else symbols('x')
        
        if limits:
            result = sp.integrate(expr, (var, limits[0], limits[1]))
            justification = f"Definite integral from {limits[0]} to {limits[1]}"
        else:
            result = sp.integrate(expr, var)
            justification = f"Indefinite integral"
        
        chain = ReasoningChain()
        chain.add_step("Integrate", result, justification)
        return chain
    
    def series(self, expr: Union[Expr, str], 
               point: Union[Expr, float] = 0, 
               order: int = 6) -> ReasoningChain:
        """Series expansion."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        var = list(expr.free_symbols)[0] if expr.free_symbols else symbols('x')
        series_expr = sp.series(expr, var, point, order).removeO()
        chain = ReasoningChain()
        chain.add_step("Series", series_expr,
                      f"Taylor series at {point} to order {order}")
        return chain
    
    def limit(self, expr: Union[Expr, str], 
              point: Union[Expr, float], 
              dir: str = '+') -> ReasoningChain:
        """Compute limit."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        var = list(expr.free_symbols)[0] if expr.free_symbols else symbols('x')
        limit_val = sp.limit(expr, var, point, dir=dir)
        chain = ReasoningChain()
        chain.add_step("Limit", limit_val,
                      f"Limit as {var} → {point}")
        return chain
    
    def substitute(self, expr: Union[Expr, str], 
                   substitutions: Dict[Symbol, Expr]) -> ReasoningChain:
        """Substitute variables."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        result = expr.subs(substitutions)
        chain = ReasoningChain()
        chain.add_step("Substitute", result,
                      f"Substituted {substitutions}")
        return chain
    
    def solve_system(self, equations: List[Union[Expr, Eq, str]],
                     variables: List[Symbol]) -> List[Dict[Symbol, Expr]]:
        """Solve system of equations."""
        eqs = []
        for eq in equations:
            if isinstance(eq, str):
                eq = self.parse(eq)
            if isinstance(eq, Expr) and not isinstance(eq, Eq):
                eq = Eq(eq, 0)
            eqs.append(eq)
        
        syms = [sp.Symbol(v) if isinstance(v, str) else v for v in variables]
        solutions = sp.solve(eqs, syms, dict=True)
        return solutions
    
    def prove_identity(self, lhs: Union[Expr, str], 
                       rhs: Union[Expr, str]) -> ReasoningChain:
        """Prove two expressions are equal."""
        lhs = self.parse(lhs) if isinstance(lhs, str) else lhs
        rhs = self.parse(rhs) if isinstance(rhs, str) else rhs
        
        diff = sp.simplify(lhs - rhs)
        chain = ReasoningChain()
        chain.add_step("LHS", lhs, "Left-hand side")
        chain.add_step("RHS", rhs, "Right-hand side")
        chain.add_step("Difference", diff, "LHS - RHS")
        
        simplified = sp.simplify(diff)
        chain.add_step("Simplified", simplified, "Simplified difference")
        
        if simplified == 0:
            chain.add_step("Proved", sp.Integer(0), "Identity holds!")
        else:
            chain.add_step("Failed", simplified, "Identity does not hold")
        
        return chain
    
    def find_pattern(self, expr: Union[Expr, str], 
                     pattern: Expr) -> List[Dict[Symbol, Expr]]:
        """Find all matches of pattern in expression."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        matches = []
        
        def find_matches(e, pattern):
            match = e.match(pattern)
            if match:
                matches.append(match)
            if isinstance(e, Expr):
                for arg in e.args:
                    find_matches(arg, pattern)
        
        find_matches(expr, pattern)
        return matches
    
    def replace_pattern(self, expr: Union[Expr, str],
                        pattern: Expr, replacement: Expr) -> ReasoningChain:
        """Replace all occurrences of pattern."""
        expr = self.parse(expr) if isinstance(expr, str) else expr
        result = expr.replace(pattern, replacement)
        chain = ReasoningChain()
        chain.add_step("Replace", result,
                      f"Replaced {pattern} with {replacement}")
        return chain


class ProgramSynthesizer:
    """
    Program synthesis via sketching and constraint solving.
    """
    
    def __init__(self, reasoner: SymbolicReasoner):
        self.reasoner = reasoner
    
    def synthesize(self, spec: str, examples: List[Tuple[Any, Any]],
                   grammar: List[str]) -> Optional[str]:
        """
        Synthesize program from specification and examples.
        
        Args:
            spec: Natural language specification
            examples: Input-output pairs
            grammar: Grammar rules for program structure
            
        Returns:
            Synthesized program as string
        """
        # This is a placeholder for program synthesis
        # Real implementation would use constraint solving / enumerative search
        return None
    
    def sketch(self, sketch: str, holes: List[str]) -> List[str]:
        """Complete a program sketch."""
        # Placeholder for sketch completion
        return []


# Convenience functions
def simplify(expr: Union[Expr, str], **kwargs) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.simplify(expr, **kwargs)

def solve(equation: Union[Expr, Eq, str], 
          variable: Optional[Symbol] = None) -> List[Expr]:
    reasoner = SymbolicReasoner()
    return reasoner.solve(equation, variable)

def factor(expr: Union[Expr, str]) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.factor(expr)

def expand(expr: Union[Expr, str]) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.expand(expr)

def differentiate(expr: Union[Expr, str], 
                  variable: Optional[Symbol] = None,
                  order: int = 1) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.differentiate(expr, variable, order)

def integrate(expr: Union[Expr, str], 
              variable: Optional[Symbol] = None,
              limits: Optional[Tuple] = None) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.integrate(expr, variable, limits)

def prove_identity(lhs: Union[Expr, str], rhs: Union[Expr, str]) -> ReasoningChain:
    reasoner = SymbolicReasoner()
    return reasoner.prove_identity(lhs, rhs)


def derive(expr: Union[Expr, str], 
           variable: Optional[Symbol] = None,
           steps: int = 5) -> ReasoningChain:
    """Derive an expression step by step."""
    reasoner = SymbolicReasoner()
    # This would implement step-by-step derivation
    # For now, return the simplified expression as a single step
    simplified = reasoner.simplify(expr)
    chain = ReasoningChain()
    chain.add_step("Original", expr, "Original expression")
    chain.add_step("Derived", simplified.expression, f"Simplified: {simplified.expression}")
    return chain