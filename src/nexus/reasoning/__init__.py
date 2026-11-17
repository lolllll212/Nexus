"""
Nexus Reasoning Engine

Core reasoning capabilities:
- Formal logic (Lean 4, Coq integration)
- Probabilistic reasoning (Bayesian networks, MCMC)
- Causal reasoning (do-calculus, counterfactuals)
- Symbolic reasoning (sympy-based)
"""

from nexus.reasoning.logic import LogicEngine, prove, verify, Theorem, Proof
from nexus.reasoning.probabilistic import ProbabilisticEngine, BayesianNetwork, infer, sample
from nexus.reasoning.causal import CausalEngine, CausalModel, intervene, counterfactual
from nexus.reasoning.symbolic import SymbolicReasoner, ReasoningChain, derive

__all__ = [
    "LogicEngine",
    "ProbabilisticEngine",
    "CausalEngine",
    "SymbolicReasoner",
    "prove",
    "verify",
    "infer",
    "sample",
    "intervene",
    "counterfactual",
    "derive",
    "Theorem",
    "Proof",
    "BayesianNetwork",
    "CausalModel",
    "ReasoningChain",
]

__version__ = "1.0.0"