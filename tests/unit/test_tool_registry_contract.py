"""Contract tests for the extended tool registry.

These exist because 17 handlers sat in ``EXTENDED_HANDLERS`` for who knows how
long without being advertised in ``TOOL_DEFS``, and nothing failed: no test
referenced any of them. Several had rotted against module APIs that no longer
existed (``OptimizerType``, ``CausalGraph``, ``jit``), so their first real call
raised ``ImportError``.

The rule this file enforces: the registry may not advertise a tool that has no
handler, may not dispatch a tool that is not advertised, and may not advertise
an enum value its handler never branches on.
"""

from __future__ import annotations

import inspect

import pytest

import nexus.infrastructure.adapters.execution.extended_tools as ext
from nexus.physics.integrators import IntegratorFactory

# Dispatchable because the *core* registry owns them; they are intentionally not
# in the extended TOOL_DEFS list.
CORE_OWNED = {"web_search", "calculator", "run_python"}

# The set reclaimed when the registry was audited: 83 handlers vs 63 advertised.
RECLAIMED = {
    "git_commit",
    "git_pull",
    "git_push",
    "math_symbolic",
    "math_numeric",
    "math_geometry",
    "math_theorem",
    "math_autodiff",
    "math_optimize",
    "physics_classical",
    "physics_integrate",
    "physics_rigid_body",
    "physics_diff",
    "reasoning_logic",
    "reasoning_probabilistic",
    "reasoning_causal",
    "reasoning_symbolic",
}

TOOL_DEFS_BY_ID = {entry["id"]: entry for entry in ext.TOOL_DEFS}


# --------------------------------------------------------------------------
# registry parity
# --------------------------------------------------------------------------
def test_tool_defs_ids_are_unique() -> None:
    ids = [entry["id"] for entry in ext.TOOL_DEFS]
    assert len(ids) == len(set(ids)), "duplicate tool ids in TOOL_DEFS"


def test_every_extended_handler_is_advertised() -> None:
    advertised = set(TOOL_DEFS_BY_ID)
    dispatch_only = set(ext.EXTENDED_HANDLERS) - CORE_OWNED - advertised
    assert not dispatch_only, (
        "these handlers are dispatchable but no tool schema exposes them: " f"{sorted(dispatch_only)}"
    )


def test_every_advertised_tool_has_a_handler() -> None:
    advertised_only = set(TOOL_DEFS_BY_ID) - set(ext.EXTENDED_HANDLERS) - CORE_OWNED
    assert not advertised_only, (
        "these tools are advertised but nothing dispatches them: " f"{sorted(advertised_only)}"
    )


def test_reclaimed_tools_are_all_registered() -> None:
    missing = RECLAIMED - set(ext.EXTENDED_HANDLERS)
    assert not missing, f"reclaimed handlers disappeared: {sorted(missing)}"
    unadvertised = RECLAIMED - set(TOOL_DEFS_BY_ID)
    assert not unadvertised, f"reclaimed tools are not advertised: {sorted(unadvertised)}"


@pytest.mark.parametrize("entry", ext.TOOL_DEFS, ids=lambda e: e["id"])
def test_tool_definition_shape(entry: dict) -> None:
    assert entry["id"] == entry["name"], f"{entry['id']} id/name must match"
    assert entry["description"].strip(), f"{entry['id']} needs a description"
    assert isinstance(entry["input"], dict), f"{entry['id']} input must be a mapping"

    for name, spec in entry["input"].items():
        assert isinstance(spec, dict), f"{entry['id']}.{name} property must be a mapping"
        assert "type" in spec, f"{entry['id']}.{name} property needs a type"

    declared = set(entry.get("required", []))
    assert declared <= set(
        entry["input"]
    ), f"{entry['id']} requires undeclared properties: {sorted(declared - set(entry['input']))}"


# --------------------------------------------------------------------------
# schema/handler drift
# --------------------------------------------------------------------------
ENUM_FIELDS = ("operation", "routine", "shape", "method")
# Physics integration validates its method against the factory, not by branching.
ENUM_EXEMPT = {("physics_integrate", "method")}


@pytest.mark.parametrize("entry", ext.TOOL_DEFS, ids=lambda e: e["id"])
def test_advertised_enum_values_are_handled(entry: dict) -> None:
    """Every enum value the schema advertises must appear in the handler.

    This is a textual check on purpose: it catches the failure mode that
    actually happened -- a schema listing an operation the handler had never
    heard of (``physics_classical`` advertised ``simulate`` as its default) --
    without trying to execute every branch.
    """
    handler = ext.EXTENDED_HANDLERS.get(entry["id"])
    if handler is None:
        pytest.skip(f"{entry['id']} is core-owned")

    source = inspect.getsource(handler)
    for field, spec in entry["input"].items():
        if (entry["id"], field) in ENUM_EXEMPT:
            continue
        if field not in ENUM_FIELDS:
            continue
        for value in spec.get("enum", []):
            assert f'"{value}"' in source or f"'{value}'" in source, (
                f"{entry['id']} advertises {field}={value!r} but the handler " "never mentions it"
            )


def test_advertised_repository_templates_exist() -> None:
    """Repository templates are a lookup table, so resolve them, not the source."""
    advertised = TOOL_DEFS_BY_ID["create_repository"]["input"]["template"]["enum"]
    missing = [name for name in advertised if name not in ext._REPOSITORY_TEMPLATE_DETAILS]
    assert not missing, f"create_repository advertises unknown templates: {missing}"


def test_physics_integrate_methods_match_the_factory() -> None:
    """The advertised integrator names must be the ones the factory accepts."""
    advertised = set(TOOL_DEFS_BY_ID["physics_integrate"]["input"]["method"]["enum"])
    factory_source = inspect.getsource(IntegratorFactory.create)
    supported = {
        name.strip().strip('"').strip("'")
        for line in factory_source.splitlines()
        if ":" in line and "#" not in line
        for name in [line.split(":")[0].strip()]
        if name and not name.startswith(("def", "integrators", "if", "return", ")", "}"))
    }
    assert (
        advertised <= supported
    ), f"physics_integrate advertises unsupported integrators: {sorted(advertised - supported)}"


def test_physics_classical_does_not_advertise_double_pendulum() -> None:
    entry = TOOL_DEFS_BY_ID["physics_classical"]
    assert "double_pendulum" not in entry["input"]["operation"]["enum"]
    assert "double_pendulum" not in entry["description"].lower()


# --------------------------------------------------------------------------
# smoke calls: the reclaimed handlers must answer, not raise
# --------------------------------------------------------------------------
SMOKE_CASES = {
    "math_symbolic": {"operation": "differentiate", "expression": "x**3", "variable": "x"},
    "math_numeric": {"operation": "integrate", "function": "x**2", "a": 0, "b": 1},
    "math_geometry": {"operation": "vector", "components": [1, 2, 3]},
    "math_theorem": {"theorem": "1 + 1 = 2"},
    "math_autodiff": {"operation": "grad", "function": "(x**2).sum()", "x": [2.0, 3.0]},
    "math_optimize": {"operation": "minimize", "function": "np.sum(x**2)", "x0": [1.0, 2.0]},
    "physics_classical": {"operation": "harmonic_oscillator", "steps": 5},
    "physics_integrate": {
        "method": "leapfrog",
        "initial": [1.0, 0.0, 0.0, 0.0],
        "steps": 5,
        "dt": 0.1,
        "dqdt": "p",
        "dpdt": "-q",
    },
    "physics_rigid_body": {"operation": "create", "mass": 2.0, "shape": "sphere", "radius": 1.0},
    "physics_diff": {"operation": "simulate", "q0": [1.0], "v0": [0.0], "steps": 5},
    "reasoning_logic": {"operation": "prove", "theorem": "1 + 1 = 2"},
    "reasoning_probabilistic": {
        "operation": "sample",
        "nodes": {
            "rain": {"probs": [0.8, 0.2]},
            "wet": {"parents": ["rain"], "probs": {"false": [0.9, 0.1], "true": [0.3, 0.7]}},
        },
        "edges": [["rain", "wet"]],
        "num_samples": 200,
        "seed": 3,
    },
    "reasoning_causal": {
        "operation": "create_model",
        "name": "smoke-model",
        "nodes": ["x", "y"],
        "edges": [["x", "y"]],
        "equations": {"x": "noise", "y": "2*x + noise"},
        "noise": {"x": {"std": 0.1}, "y": {"std": 0.1}},
    },
    "reasoning_symbolic": {"operation": "simplify", "expression": "x + x"},
}

# These need an approval token or a configured remote; registration is all we
# assert here, and the git_commit guard is covered separately.
APPROVAL_GATED = {"git_commit", "git_pull", "git_push"}


@pytest.mark.parametrize("tool_id", sorted(RECLAIMED & set(SMOKE_CASES)))
async def test_reclaimed_tool_answers_a_smoke_call(tool_id: str) -> None:
    result = await ext.EXTENDED_HANDLERS[tool_id](SMOKE_CASES[tool_id])

    assert isinstance(result, dict), f"{tool_id} must return a mapping, got {type(result)}"
    # TypeError/AttributeError/ImportError used to escape as raw exceptions. If a
    # handler reports one now it is at least reporting it as an error.
    message = str(result.get("error", ""))
    assert "ImportError" not in message, f"{tool_id} imports a symbol that does not exist: {message}"
    assert "has no attribute" not in message, f"{tool_id} calls a missing attribute: {message}"
    assert "unexpected keyword" not in message, f"{tool_id} passes a bad kwarg: {message}"


async def test_math_symbolic_smoke_is_actually_correct() -> None:
    result = await ext.EXTENDED_HANDLERS["math_symbolic"](
        {"operation": "differentiate", "expression": "x**3", "variable": "x"}
    )
    assert result["result"] == "3*x**2"


async def test_math_numeric_reports_error_estimate_not_error() -> None:
    result = await ext.EXTENDED_HANDLERS["math_numeric"](
        {"operation": "integrate", "function": "x**2", "a": 0, "b": 1}
    )
    assert result["result"] == pytest.approx(1 / 3)
    # A quadrature error ESTIMATE under the key "error" reads as a failure.
    assert "error_estimate" in result
    assert "error" not in result


async def test_physics_rigid_body_reports_the_tensor_not_an_object_id() -> None:
    result = await ext.EXTENDED_HANDLERS["physics_rigid_body"](
        {"operation": "create", "mass": 2.0, "shape": "sphere", "radius": 1.0}
    )
    # Solid sphere: I = 2/5 m r^2 = 0.8
    assert result["inertia"]["Ixx"] == pytest.approx(0.8)
    assert "body_id" not in result


async def test_git_commit_refuses_without_a_message() -> None:
    result = await ext.EXTENDED_HANDLERS["git_commit"]({})
    assert result["committed"] is False
    assert "message" in result["error"]


def test_git_mutations_are_registered() -> None:
    for tool_id in APPROVAL_GATED:
        assert tool_id in ext.EXTENDED_HANDLERS
        assert tool_id in TOOL_DEFS_BY_ID
