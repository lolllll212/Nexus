"""Regression tests for engine defects the tool audit exposed.

Each test here corresponds to a bug that made a tool return a wrong answer
without raising: a symbolic operation against the wrong symbol object, a rotor
whose bivector was zero, a solver calling itself, a mediation analysis that
reported every path as fully mediated. None of them failed loudly, which is why
none of them were noticed.
"""

from __future__ import annotations

import numpy as np
import pytest
import sympy as sp

from nexus.infrastructure.adapters.execution import extended_tools as ext
from nexus.math import SymbolicEngine
from nexus.math.geometry import Multivector, geometric_product, rotate_vector, rotor_3d
from nexus.physics import State, harmonic_oscillator
from nexus.physics.classical import double_pendulum
from nexus.reasoning import CausalEngine, SymbolicReasoner


# --------------------------------------------------------------------------
# SymbolicEngine: symbol identity
# --------------------------------------------------------------------------
def test_parse_binds_free_symbols_to_the_engine_symbol() -> None:
    engine = SymbolicEngine()
    parsed = engine._parse("x**2 + y")
    # A plain sp.Symbol("x") is NOT the same object as engine.x (real=True), so
    # every operation against engine.x saw the expression as a constant.
    assert parsed.free_symbols == {engine.x, engine.y}
    assert engine.x in parsed.free_symbols


@pytest.mark.parametrize(
    ("operation", "kwargs", "expected"),
    [
        ("integrate", {"limits": (0, 1)}, sp.Rational(1, 3)),
        ("differentiate", {}, 3 * sp.Symbol("x", real=True) ** 2),
        ("simplify", {}, sp.Integer(1)),
    ],
)
def test_symbolic_string_operations_are_correct(operation: str, kwargs: dict, expected) -> None:
    engine = SymbolicEngine()
    source = {
        "integrate": "x**2",
        "differentiate": "x**3",
        "simplify": "sin(x)**2 + cos(x)**2",
    }[operation]
    result = getattr(engine, operation)(source, **kwargs)
    assert sp.simplify(result.expression - expected) == 0


def test_limit_of_sinc_is_one() -> None:
    # Returned the unevaluated expression "sin(x)/x" because the limit was
    # taken over a symbol the expression did not contain.
    assert SymbolicEngine().limit("sin(x)/x", 0).expression == 1


def test_fourier_transform_is_not_zero() -> None:
    # Returned 0: the Gaussian's "x" was not the engine's "x".
    result = SymbolicEngine().fourier_transform("exp(-x**2)").expression
    assert result != 0
    assert "exp" in str(result)


def test_differentiate_accepts_a_plain_symbol_for_a_declared_variable() -> None:
    """Callers pass symbol("x"); that must mean the same thing as engine.x.

    The tool handler built ``Symbol("x")`` from its parameters, which is a
    different object from ``engine.x``; differentiation then produced 0.
    """
    engine = SymbolicEngine()
    by_name = engine.differentiate("x**3", sp.Symbol("x")).expression
    by_default = engine.differentiate("x**3").expression
    assert by_name == by_default == 3 * engine.x**2


def test_symbol_coercion_keeps_assumptions_for_unknown_names() -> None:
    engine = SymbolicEngine()
    assert engine._symbol("x") is engine.x
    assert engine._symbol(sp.Symbol("x")) is engine.x
    assert engine._symbol(None) is None
    other = engine._symbol("w")
    assert str(other) == "w" and other != engine.x


# --------------------------------------------------------------------------
# Geometry: rotors
# --------------------------------------------------------------------------
def test_z_axis_rotor_has_a_nonzero_bivector() -> None:
    # bivector was sin(half) * outer(axis, [0,0,1]) -- identically zero for a
    # z-axis rotation, leaving a "rotor" that was just a scalar.
    rotor = rotor_3d(np.pi / 2, np.array([0.0, 0.0, 1.0]))
    assert np.abs(rotor.bivector).sum() > 0
    assert rotor.scalar == pytest.approx(np.cos(np.pi / 4))


@pytest.mark.parametrize(
    ("vector", "angle", "axis", "expected"),
    [
        ([1.0, 0.0, 0.0], np.pi / 2, [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]),
        ([0.0, 1.0, 0.0], np.pi / 2, [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]),
        ([0.0, 1.0, 0.0], np.pi / 2, [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]),
        ([0.0, 1.0, 0.0], np.pi, [1.0, 0.0, 0.0], [0.0, -1.0, 0.0]),
    ],
)
def test_rotation_matches_the_right_hand_rule(vector, angle, axis, expected) -> None:
    rotated = rotate_vector(np.array(vector), rotor_3d(angle, np.array(axis)))
    assert rotated == pytest.approx(expected, abs=1e-12)


def test_rotation_preserves_length() -> None:
    v = np.array([3.0, 4.0, 0.0])
    rotated = rotate_vector(v, rotor_3d(0.7, np.array([1.0, 1.0, 1.0])))
    assert np.linalg.norm(rotated) == pytest.approx(5.0)


def test_rotation_rejects_a_non_3d_vector() -> None:
    with pytest.raises(ValueError):
        rotate_vector(np.array([1.0, 0.0]), rotor_3d(0.0, np.array([0.0, 0.0, 1.0])))


@pytest.mark.xfail(
    strict=True,
    reason=(
        "geometric_product's vector part omits the bivector contraction, so "
        "R v R~ collapses to scalar**2 * v. rotate_vector works around it; if "
        "this ever passes, fix geometric_product and drop the workaround."
    ),
)
def test_geometric_product_can_sandwich_a_vector() -> None:
    rotor = rotor_3d(np.pi / 2, np.array([0.0, 0.0, 1.0]))
    vector_mv = Multivector(vector=np.array([1.0, 0.0, 0.0]))
    sandwich = geometric_product(geometric_product(rotor, vector_mv), rotor.reverse())
    assert sandwich.vector == pytest.approx([0.0, 1.0, 0.0])


# --------------------------------------------------------------------------
# SymbolicReasoner
# --------------------------------------------------------------------------
def test_reasoner_solve_returns_roots() -> None:
    # The module-level ``solve()`` wrapper shadowed sympy's, so the class method
    # called itself with ``dict=True`` and raised TypeError.
    assert sorted(SymbolicReasoner().solve("x**2 - 4"), key=str) == [-2, 2]


def test_reasoner_solve_system_accepts_names() -> None:
    solutions = SymbolicReasoner().solve_system(["x + y - 3", "x - y - 1"], ["x", "y"])
    assert len(solutions) == 1
    solved = {str(k): v for k, v in solutions[0].items()}
    assert solved == {"x": 2, "y": 1}


def test_reasoner_step_label_names_the_resolved_variable() -> None:
    chain = SymbolicReasoner().differentiate("x**3")
    label = chain.steps[0][0]
    assert "None" not in label, f"step label leaked a missing variable: {label!r}"


# --------------------------------------------------------------------------
# CausalEngine
# --------------------------------------------------------------------------
def _mediating_model() -> CausalEngine:
    """x -> m -> y with a direct x -> y edge.

    y = 2x + 4m + noise, m = 3x + noise, so the total effect is 14 and the
    natural direct effect is 2.
    """
    engine = CausalEngine()
    graph = engine.create_graph("g", ["x", "m", "y"], [("x", "m"), ("m", "y"), ("x", "y")])
    engine.create_model(
        "linear",
        graph,
        {
            "x": lambda parents, noise: noise,
            "m": lambda parents, noise: 3.0 * parents["x"] + noise,
            "y": lambda parents, noise: 2.0 * parents["x"] + 4.0 * parents["m"] + noise,
        },
        {
            "x": lambda n: np.random.normal(0.0, 1.0, n),
            "m": lambda n: np.random.normal(0.0, 0.1, n),
            "y": lambda n: np.random.normal(0.0, 0.1, n),
        },
    )
    return engine


def test_mediate_recovers_the_structural_effects() -> None:
    # _total_effect called intervene({x: 1}) and raised TypeError; _direct_effect
    # returned a hardcoded 0.0, so every effect was reported as fully mediated.
    np.random.seed(0)
    effects = _mediating_model().mediate("linear", "x", "y", "m")
    assert effects["total_effect"] == pytest.approx(14.0, abs=0.5)
    assert effects["direct_effect"] == pytest.approx(2.0, abs=0.5)
    assert effects["indirect_effect"] == pytest.approx(12.0, abs=0.5)
    assert 0.5 < effects["proportion_mediated"] < 1.0


def test_mediate_rejects_unknown_names() -> None:
    engine = _mediating_model()
    with pytest.raises(KeyError, match="unknown nodes"):
        engine.mediate("linear", "x", "y", "not_a_node")


def test_scalar_intervention_returns_a_full_sample() -> None:
    engine = _mediating_model()
    samples = engine.models["linear"].sample(n=50, interventions={"x": 1.0})
    assert samples["x"].shape == (50,)
    assert np.all(samples["x"] == 1.0)
    # y still varies because of its noise term.
    assert np.std(samples["y"]) > 0


# --------------------------------------------------------------------------
# Physics
# --------------------------------------------------------------------------
def test_double_pendulum_refuses_instead_of_returning_wrong_physics() -> None:
    # It used to close over an undefined ``q`` (NameError on first evaluation)
    # and, even with that name, cannot be expressed as T(p) + V(q).
    with pytest.raises(NotImplementedError, match="non-separable"):
        double_pendulum()


def test_harmonic_oscillator_still_integrates() -> None:
    system = harmonic_oscillator(k=1.0, m=1.0)
    trajectory = system.simulate(State(q=np.array([1.0]), p=np.array([0.0])), dt=0.01, steps=50)
    assert len(trajectory.states) == 51
    # Leapfrog is symplectic, so energy should not drift on this timescale.
    energies = [system.hamiltonian.energy(state) for state in trajectory.states]
    assert max(energies) - min(energies) < 0.05


# --------------------------------------------------------------------------
# Bayesian network handler
# --------------------------------------------------------------------------
RAIN_NETWORK = {
    "nodes": {
        "rain": {"probs": [0.8, 0.2]},
        "wet": {"parents": ["rain"], "probs": {"false": [0.9, 0.1], "true": [0.3, 0.7]}},
    },
    "edges": [["rain", "wet"]],
}


async def test_forward_sampling_matches_the_network() -> None:
    # BayesianNetwork.sample in the engine is a placeholder, so the handler
    # implements its own sampling. P(rain)=0.2 and P(wet)=0.22 analytically.
    result = await ext.EXTENDED_HANDLERS["reasoning_probabilistic"](
        {"operation": "sample", "num_samples": 20000, "seed": 11, **RAIN_NETWORK}
    )
    assert result["probabilities"]["rain"] == pytest.approx(0.2, abs=0.02)
    assert result["probabilities"]["wet"] == pytest.approx(0.22, abs=0.02)


async def test_conditioning_increases_the_posterior() -> None:
    # P(rain|wet) = 0.14/0.22 ~= 0.636, well above the 0.2 prior.
    result = await ext.EXTENDED_HANDLERS["reasoning_probabilistic"](
        {
            "operation": "infer",
            "evidence": {"wet": True},
            "query": "rain",
            "num_samples": 20000,
            "seed": 11,
            **RAIN_NETWORK,
        }
    )
    assert result["posterior"]["p_true"] == pytest.approx(0.636, abs=0.05)
    assert result["posterior"]["p_true"] + result["posterior"]["p_false"] == pytest.approx(1.0)


async def test_cyclic_network_is_rejected() -> None:
    result = await ext.EXTENDED_HANDLERS["reasoning_probabilistic"](
        {
            "operation": "create_network",
            "nodes": {"a": {"probs": [0.5, 0.5]}, "b": {"probs": [0.5, 0.5]}},
            "edges": [["a", "b"], ["b", "a"]],
        }
    )
    assert "cycle" in result["error"]


async def test_missing_conditional_table_is_reported() -> None:
    result = await ext.EXTENDED_HANDLERS["reasoning_probabilistic"](
        {
            "operation": "sample",
            "nodes": {
                "rain": {"probs": [0.8, 0.2]},
                "wet": {"parents": ["rain"], "probs": {"true": [0.3, 0.7]}},
            },
            "edges": [["rain", "wet"]],
            "num_samples": 10,
        }
    )
    assert "wet" in result["error"]
