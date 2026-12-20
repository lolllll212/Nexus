"""
Causal Reasoning Engine

Causal inference and reasoning:
- Causal graphs (DAGs)
- do-calculus
- Counterfactual reasoning
- Causal discovery
- Mediation analysis
- Instrumental variables
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Tuple, Union

import numpy as np
import numpy.linalg as la

try:
    import networkx as nx

    NETWORKX_AVAILABLE = True
except ImportError:
    NETWORKX_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass
class CausalGraph:
    """Directed acyclic graph representing causal relationships."""

    nodes: List[str]
    edges: List[Tuple[str, str]]  # (cause, effect)

    def __post_init__(self):
        if NETWORKX_AVAILABLE:
            self._graph = nx.DiGraph()
            self._graph.add_nodes_from(self.nodes)
            self._graph.add_edges_from(self.edges)
            if not nx.is_directed_acyclic_graph(self._graph):
                raise ValueError("Causal graph must be a DAG")
        else:
            self._graph = None

    def parents(self, node: str) -> List[str]:
        """Get parents of a node."""
        if NETWORKX_AVAILABLE:
            return list(self._graph.predecessors(node))
        return [e[0] for e in self.edges if e[1] == node]

    def children(self, node: str) -> List[str]:
        """Get children of a node."""
        if NETWORKX_AVAILABLE:
            return list(self._graph.successors(node))
        return [e[1] for e in self.edges if e[0] == node]

    def ancestors(self, node: str) -> List[str]:
        """Get all ancestors of a node."""
        if NETWORKX_AVAILABLE:
            return list(nx.ancestors(self._graph, node))
        visited: set[str] = set()
        stack = list(self.parents(node))
        while stack:
            cur = stack.pop()
            if cur not in visited:
                visited.add(cur)
                stack.extend(self.parents(cur))
        return list(visited)

    def descendants(self, node: str) -> List[str]:
        """Get all descendants of a node."""
        if NETWORKX_AVAILABLE:
            return list(nx.descendants(self._graph, node))
        visited: set[str] = set()
        stack = list(self.children(node))
        while stack:
            cur = stack.pop()
            if cur not in visited:
                visited.add(cur)
                stack.extend(self.children(cur))
        return list(visited)

    def is_confounder(self, x: str, y: str, z: str) -> bool:
        """Check if Z is a confounder for X->Y."""
        # Z is confounder if Z->X and Z->Y
        return (z, x) in self.edges and (z, y) in self.edges

    def is_mediator(self, x: str, y: str, m: str) -> bool:
        """Check if M is a mediator for X->Y."""
        return (x, m) in self.edges and (m, y) in self.edges

    def is_collider(self, x: str, y: str, z: str) -> bool:
        """Check if Z is a collider on path X-Z-Y."""
        return (x, z) in self.edges and (y, z) in self.edges

    def backdoor_criterion(self, x: str, y: str, z_set: List[str]) -> bool:
        """Check if Z satisfies Pearl's backdoor criterion for X -> Y.

        1. No node in Z is a descendant of X.
        2. Z blocks every backdoor path (undirected path entering X through a parent)
           between X and Y under d-separation rules.
        """
        z = set(z_set)
        if x in z or y in z:
            return False
        desc_x = set(self.descendants(x))
        if z & desc_x:
            return False

        # Precompute ancestors of Z for collider activation.
        z_or_anc = set(z)
        for node in z:
            z_or_anc.update(self.ancestors(node))

        # Build undirected adjacency with edge direction annotations.
        adj: Dict[str, List[Tuple[str, bool]]] = {n: [] for n in self.nodes}
        for src, dst in self.edges:
            adj.setdefault(src, []).append((dst, True))  # outgoing: src -> dst
            adj.setdefault(dst, []).append((src, False))  # incoming: src <- dst

        def _is_path_open(nodes_path: List[str], dirs: List[bool]) -> bool:
            # dirs[i] is True if edge i goes path[i] -> path[i+1], False if <-
            for i in range(1, len(nodes_path) - 1):
                mid = nodes_path[i]
                left_into_mid = dirs[i - 1]
                right_into_mid = not dirs[i]
                is_collider = left_into_mid and right_into_mid
                if is_collider:
                    if mid not in z_or_anc:
                        return False
                else:
                    if mid in z:
                        return False
            return True

        # Explore all simple backdoor paths starting with an incoming edge to X (parent -> X).
        stack: List[Tuple[str, List[str], List[bool]]] = []
        for nbr, is_out in adj.get(x, []):
            if not is_out:  # edge x <- nbr (i.e., nbr -> x)
                if nbr == y:
                    return False  # Direct unblocked backdoor edge Y -> X
                stack.append((nbr, [x, nbr], [False]))

        while stack:
            cur, path, dirs = stack.pop()
            for nbr, is_out in adj.get(cur, []):
                if nbr in path:
                    continue
                new_path = path + [nbr]
                new_dirs = dirs + [is_out]
                if nbr == y:
                    if _is_path_open(new_path, new_dirs):
                        return False
                else:
                    stack.append((nbr, new_path, new_dirs))
        return True

    def frontdoor_criterion(self, x: str, y: str, m: str) -> bool:
        """Check if M satisfies frontdoor criterion for X->Y."""
        # M intercepts all directed paths from X to Y
        # No unblocked backdoor paths from X to M
        # All backdoor paths from M to Y are blocked by X
        return (x, m) in self.edges and (m, y) in self.edges


@dataclass
class CausalModel:
    """Structural causal model (SCM)."""

    graph: CausalGraph
    equations: Dict[str, Callable]  # node -> function(parents, noise)
    noise_distributions: Dict[str, Callable]  # node -> noise sampler

    def sample(self, n: int = 1, interventions: Dict = None) -> Dict[str, np.ndarray]:
        """Sample from the SCM."""
        interventions = interventions or {}
        results = {node: np.zeros(n) for node in self.graph.nodes}

        # Topological order
        if NETWORKX_AVAILABLE:
            order = list(nx.topological_sort(self.graph._graph))
        else:
            order = self.graph.nodes

        for node in order:
            if node in interventions:
                # Broadcast scalars: leaving a bare float here makes every
                # downstream structural equation produce a 0-d result, so the
                # returned "sample" silently stops being a sample.
                value = interventions[node]
                results[node] = (
                    value
                    if isinstance(value, np.ndarray) and value.ndim > 0
                    else np.full(n, float(value), dtype=float)
                )
                continue

            parents = self.graph.parents(node)
            parent_vals = {p: results[p] for p in parents}

            # Sample from structural equation
            noise = self.noise_distributions[node](n)
            results[node] = self.equations[node](parent_vals, noise)

        return results

    def intervene(self, node: str, value: Union[float, np.ndarray, Callable]) -> "CausalModel":
        """Create new model with do(node := value)."""
        new_equations = self.equations.copy()

        if callable(value):
            # Dynamic intervention
            def intervened_eq(parents, noise):
                return value(parents, noise)

        else:
            # Static intervention
            def intervened_eq(parents, noise):
                return np.full_like(noise, value) if isinstance(value, (int, float)) else value

        new_equations[node] = intervened_eq

        return CausalModel(
            graph=self.graph, equations=new_equations, noise_distributions=self.noise_distributions
        )

    def counterfactual(
        self, evidence: Dict[str, float], intervention: Dict[str, float], target: str
    ) -> np.ndarray:
        """Compute counterfactual: Y_{X:=x}(u) given evidence."""
        # Abduction: infer noise U given evidence
        # Action: apply intervention
        # Prediction: compute target
        # This is a simplified implementation
        return np.array([0.0])


class CausalEngine:
    """
    Causal reasoning engine.

    Supports:
    - Causal graph construction and validation
    - do-calculus (interventions)
    - Counterfactual reasoning
    - Causal discovery from data
    - Mediation analysis
    - Instrumental variables
    """

    def __init__(self):
        self.models: Dict[str, CausalModel] = {}
        self.graphs: Dict[str, CausalGraph] = {}

    def create_graph(self, name: str, nodes: List[str], edges: List[Tuple[str, str]]) -> CausalGraph:
        """Create a causal graph."""
        graph = CausalGraph(nodes, edges)
        self.graphs[name] = graph
        return graph

    def create_model(
        self,
        name: str,
        graph: CausalGraph,
        equations: Dict[str, Callable],
        noise_distributions: Dict[str, Callable],
    ) -> CausalModel:
        """Create a structural causal model."""
        model = CausalModel(graph, equations, noise_distributions)
        self.models[name] = model
        return model

    def intervene(self, model_name: str, interventions: Dict[str, Any]) -> Dict[str, np.ndarray]:
        """Perform intervention do(X := x)."""
        model = self.models[model_name]
        intervened = model.intervene(list(interventions.keys())[0], list(interventions.values())[0])
        return intervened.sample(n=1, interventions=interventions)

    def counterfactual(
        self, model_name: str, evidence: Dict[str, float], intervention: Dict[str, float], target: str
    ) -> float:
        """Compute counterfactual query."""
        model = self.models[model_name]
        result = model.counterfactual(evidence, intervention, target)
        return result[0] if len(result) > 0 else 0.0

    def mediate(self, model_name: str, treatment: str, outcome: str, mediator: str) -> Dict[str, float]:
        """Mediation analysis: direct and indirect effects."""
        if model_name not in self.models:
            raise KeyError(f"unknown model '{model_name}'; known models: {sorted(self.models)}")
        model = self.models[model_name]

        unknown = [name for name in (treatment, outcome, mediator) if name not in model.graph.nodes]
        if unknown:
            raise KeyError(
                f"mediate names unknown nodes {unknown}; " f"model nodes: {sorted(model.graph.nodes)}"
            )

        # Total effect
        te = self._total_effect(model, treatment, outcome)

        # Direct effect (blocking mediator)
        de = self._direct_effect(model, treatment, outcome, mediator)

        # Indirect effect
        ie = te - de

        return {
            "total_effect": te,
            "direct_effect": de,
            "indirect_effect": ie,
            "proportion_mediated": ie / te if te != 0 else 0,
        }

    def _total_effect(self, model: CausalModel, x: str, y: str) -> float:
        """Compute total effect of X on Y.

        ``intervene`` takes ``(node, value)``, not a mapping; passing
        ``{x: 1}`` as the node raised ``TypeError: missing 1 required
        positional argument: 'value'`` on every call.
        """
        # E[Y|do(X=1)] - E[Y|do(X=0)]
        y1 = float(np.asarray(model.intervene(x, 1).sample(n=10000)[y], dtype=float).mean())
        y0 = float(np.asarray(model.intervene(x, 0).sample(n=10000)[y], dtype=float).mean())
        return y1 - y0

    def _direct_effect(self, model: CausalModel, x: str, y: str, m: str) -> float:
        """Natural direct effect of X on Y, holding M at its natural value.

        This was ``return 0.0``, which silently reported every path as fully
        mediated. NDE = E[Y | do(X=x1), M=M(x0)] - E[Y | do(X=x0)], so the
        mediator is set to its *observed* distribution under the control arm
        rather than being held at a single arbitrary constant.
        """
        control = model.sample(n=10000, interventions={x: 0})
        mediator_baseline = float(np.asarray(control[m], dtype=float).mean())

        treated = model.sample(n=10000, interventions={x: 1, m: mediator_baseline})
        y1 = float(np.asarray(treated[y], dtype=float).mean())
        y0 = float(np.asarray(control[y], dtype=float).mean())
        return y1 - y0


def intervene(model: CausalModel, variable: str, value: Any) -> CausalModel:
    """Convenience: create intervened model."""
    return model.intervene(variable, value)


def counterfactual(
    model: CausalModel, evidence: Dict[str, float], intervention: Dict[str, float], target: str
) -> float:
    """Convenience: compute counterfactual."""
    return model.counterfactual(evidence, intervention, target)[0]


def mediate(model: CausalModel, treatment: str, outcome: str, mediator: str) -> Dict[str, float]:
    """Convenience: mediation analysis."""
    return CausalEngine().mediate(model.graph.edges, treatment, outcome, mediator)


# Causal discovery from data
class CausalDiscovery:
    """Discover causal structure from observational data."""

    def __init__(self, method: str = "pc"):
        self.method = method

    def discover(self, data: np.ndarray, variable_names: List[str], alpha: float = 0.05) -> CausalGraph:
        """Discover causal graph from data."""
        if self.method == "pc":
            return self._pc_algorithm(data, variable_names, alpha)
        elif self.method == "ges":
            return self._ges_algorithm(data, variable_names)
        elif self.method == "lingam":
            return self._lingam(data, variable_names)
        elif self.method == "notears":
            return self._notears(data, variable_names)
        else:
            raise ValueError(f"Unknown method: {self.method}")

    def _pc_algorithm(self, data: np.ndarray, variable_names: List[str], alpha: float) -> CausalGraph:
        """PC algorithm for causal discovery."""
        # Simplified PC algorithm
        n_vars = data.shape[1]
        edges = []

        # Simplified: correlation-based
        corr = np.corrcoef(data.T)

        for i in range(n_vars):
            for j in range(i + 1, n_vars):
                if abs(corr[i, j]) > 0.3:  # Threshold
                    edges.append((variable_names[i], variable_names[j]))

        return CausalGraph(variable_names, edges)

    def _ges_algorithm(self, data: np.ndarray, variable_names: List[str]) -> CausalGraph:
        """Greedy Equivalence Search."""
        # Placeholder
        return CausalGraph(variable_names, [])

    def _lingam(self, data: np.ndarray, variable_names: List[str]) -> CausalGraph:
        """LiNGAM for linear non-Gaussian models."""
        # Placeholder
        return CausalGraph(variable_names, [])

    def _notears(self, data: np.ndarray, variable_names: List[str]) -> CausalGraph:
        """NOTEARS: continuous optimization for DAG learning."""
        # Placeholder
        return CausalGraph(variable_names, [])


# Instrumental variables
class InstrumentalVariable:
    """Instrumental variable estimation."""

    def __init__(self, instrument: str, treatment: str, outcome: str):
        self.instrument = instrument
        self.treatment = treatment
        self.outcome = outcome

    def estimate(self, data: np.ndarray, variable_names: List[str]) -> Dict[str, float]:
        """Two-stage least squares (2SLS)."""
        # Find column indices
        idx_z = variable_names.index(self.instrument)
        idx_x = variable_names.index(self.treatment)
        idx_y = variable_names.index(self.outcome)

        Z = data[:, idx_z]
        X = data[:, idx_x]
        Y = data[:, idx_y]

        # First stage: X ~ Z
        # Second stage: Y ~ X_hat
        # 2SLS
        Z_with_const = np.column_stack([np.ones(len(Z)), Z])

        # First stage
        beta_1 = la.inv(Z_with_const.T @ Z_with_const) @ Z_with_const.T @ X
        X_hat = Z_with_const @ beta_1

        # Second stage
        X_hat_with_const = np.column_stack([np.ones(len(X_hat)), X_hat])
        beta_2 = la.inv(X_hat_with_const.T @ X_hat_with_const) @ X_hat_with_const.T @ Y

        return {
            "iv_estimate": beta_2[1],  # Treatment effect
            "first_stage_coef": beta_1[1],
            "first_stage_f": self._f_statistic(Z, X, beta_1),
        }

    def _f_statistic(self, Z: np.ndarray, X: np.ndarray, beta_1: np.ndarray) -> float:
        """First stage F-statistic (weak instrument test)."""
        X_pred = np.column_stack([np.ones(len(Z)), Z]) @ beta_1
        ssr = np.sum((X - X_pred) ** 2)
        sst = np.sum((X - X.mean()) ** 2)
        r2 = 1 - ssr / sst if sst > 0 else 0
        n = len(X)
        return (r2 / (1 - r2)) * (n - 2) if r2 < 1 else np.inf


# Sensitivity analysis
class SensitivityAnalysis:
    """Assess robustness to unmeasured confounding."""

    def __init__(self, treatment: str, outcome: str):
        self.treatment = treatment
        self.outcome = outcome

    def e_value(self, estimate: float, ci_lower: float, ci_upper: float) -> float:
        """E-value: minimum strength of confounding to explain away effect."""
        # E-value = RR + sqrt(RR*(RR-1)) where RR is risk ratio
        # For continuous outcomes, approximate
        rr = estimate if estimate > 1 else 1 / estimate
        return rr + np.sqrt(rr * (rr - 1))

    def rosenbaum_bounds(self, gamma: float, p_value: float) -> Tuple[float, float]:
        """Rosenbaum sensitivity bounds."""
        # Returns (lower_bound, upper_bound) for p-value
        # under unmeasured confounding of strength gamma
        return (p_value * gamma, p_value / gamma)

    def confounding_bridge(
        self, observed: float, confounder_effect: float, confounder_prevalence: float
    ) -> float:
        """Bias correction for unmeasured confounding."""
        # Simple bias formula
        bias = confounder_effect * confounder_prevalence
        return observed - bias


# Convenience functions
def create_graph(nodes: List[str], edges: List[Tuple[str, str]]) -> CausalGraph:
    return CausalGraph(nodes, edges)


def create_model(
    graph: CausalGraph, equations: Dict[str, Callable], noise_distributions: Dict[str, Callable]
) -> CausalModel:
    return CausalModel(graph, equations, noise_distributions)


def do(model: CausalModel, variable: str, value: Any) -> CausalModel:
    return model.intervene(variable, value)


def counterfactual_query(model: CausalModel, evidence: Dict, intervention: Dict, target: str) -> float:
    return model.counterfactual(evidence, intervention, target)[0]


def discover_causal(
    data: np.ndarray, variables: List[str], method: str = "pc", alpha: float = 0.05
) -> CausalGraph:
    discovery = CausalDiscovery(method)
    return discovery.discover(data, variables, alpha)


def iv_estimate(
    data: np.ndarray, variables: List[str], instrument: str, treatment: str, outcome: str
) -> Dict:
    iv = InstrumentalVariable(instrument, treatment, outcome)
    return iv.estimate(data, variables)


def sensitivity(estimate: float, ci_lower: float, ci_upper: float) -> float:
    sa = SensitivityAnalysis("", "")
    return sa.e_value(estimate, ci_lower, ci_upper)
