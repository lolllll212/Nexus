"""Deterministic multi-domain world simulator for dreaming phase 3.

Real-world-condition simulation here means *numerically checkable* models with
explicit invariants, not a claim of full-fidelity digital twins:

============ ============================= ======================================
domain       model                         invariant that decides ``verified``
============ ============================= ======================================
physics      RK4 harmonic / projectile     energy conservation or dissipation
chemistry    RK4 mass-action A->B->C       total mass conservation
biology      RK4 SIR epidemic              S+I+R conservation, non-negativity
quantum      complex state vector + gates  unit norm; Bell-state probabilities
math         exact integer identities      exact equality (no floats)
coding       AST of a supplied snippet     syntax + declared asserts
robotics     2D differential-drive + PD    distance-to-goal decreases, bounded u
============ ============================= ======================================

Everything runs offline in pure Python (no numpy / torch / external services).
Coding execution in a real container stays the job of ``DockerSandbox``; this
module only validates the scaffold. The simulator is used by
``SimulationUseCase.run_world`` and the robotics endpoint.
"""

from __future__ import annotations

import ast
import cmath
import hashlib
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SimulationDomain(str, Enum):
    CODING = "coding"
    BIOLOGY = "biology"
    PHYSICS = "physics"
    MATH = "math"
    CHEMISTRY = "chemistry"
    QUANTUM = "quantum"
    ROBOTICS = "robotics"


@dataclass(frozen=True)
class SimulationSpec:
    domain: SimulationDomain | str
    name: str
    params: dict[str, Any] = field(default_factory=dict)
    steps: int = 100
    dt: float = 0.02
    tolerance: float = 1e-3

    @property
    def domain_value(self) -> str:
        return self.domain.value if isinstance(self.domain, SimulationDomain) else str(self.domain)


@dataclass
class SimulationReport:
    domain: str
    name: str
    verified: bool
    invariant: str
    max_error: float = 0.0
    steps: int = 0
    trajectory: list[dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    checksum: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "name": self.name,
            "verified": self.verified,
            "invariant": self.invariant,
            "max_error": round(self.max_error, 8),
            "steps": self.steps,
            "trajectory": self.trajectory,
            "notes": self.notes,
            "checksum": self.checksum,
        }


@dataclass
class WorldSimulationResult:
    reports: list[SimulationReport] = field(default_factory=list)
    phase: str = "pre_board"
    allowed: bool = True
    reason: str = ""

    @property
    def all_verified(self) -> bool:
        return bool(self.reports) and all(r.verified for r in self.reports)

    @property
    def domains(self) -> list[str]:
        return sorted({r.domain for r in self.reports})

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "allowed": self.allowed,
            "reason": self.reason,
            "all_verified": self.all_verified,
            "domains": self.domains,
            "reports": [r.to_dict() for r in self.reports],
        }


# ── Numerical core ──────────────────────────────────────────────────────────


def rk4_step(state: list[float], derivative, dt: float) -> list[float]:
    """One classical RK4 step on a flat state vector."""
    k1 = derivative(state)
    k2 = derivative([s + 0.5 * dt * k for s, k in zip(state, k1)])
    k3 = derivative([s + 0.5 * dt * k for s, k in zip(state, k2)])
    k4 = derivative([s + dt * k for s, k in zip(state, k3)])
    return [s + (dt / 6.0) * (a + 2.0 * b + 2.0 * c + d) for s, a, b, c, d in zip(state, k1, k2, k3, k4)]


def _finite(values: list[float]) -> bool:
    return all(math.isfinite(v) for v in values)


def _report(
    spec: SimulationSpec,
    verified: bool,
    invariant: str,
    error: float,
    trajectory: list[dict[str, Any]],
    notes: str,
) -> SimulationReport:
    payload = repr((spec.domain_value, spec.name, spec.params, trajectory[-4:]))
    return SimulationReport(
        domain=spec.domain_value,
        name=spec.name,
        verified=verified,
        invariant=invariant,
        max_error=error,
        steps=len(trajectory),
        trajectory=trajectory[:24],
        notes=notes,
        checksum=hashlib.sha256(payload.encode()).hexdigest()[:16],
    )


# ── Domain solvers ──────────────────────────────────────────────────────────


def _physics(spec: SimulationSpec) -> SimulationReport:
    model = str(spec.params.get("model", "harmonic"))
    if model == "projectile":
        v0 = float(spec.params.get("v0", 20.0))
        angle = float(spec.params.get("angle", 0.8))
        g = float(spec.params.get("g", 9.81))
        drag = float(spec.params.get("drag", 0.1))
        vx, vy = v0 * math.cos(angle), v0 * math.sin(angle)
        x, y = 0.0, 0.0
        energy0 = 0.5 * (vx * vx + vy * vy) + g * y
        trajectory = []
        for step in range(spec.steps):
            vx -= drag * vx * spec.dt
            vy -= (g + drag * vy) * spec.dt
            x += vx * spec.dt
            y += vy * spec.dt
            if y < 0:
                break
            energy = 0.5 * (vx * vx + vy * vy) + g * y
            trajectory.append({"step": step, "x": round(x, 5), "y": round(y, 5), "energy": round(energy, 6)})
        monotone = all(
            b["energy"] <= a["energy"] + spec.tolerance for a, b in zip(trajectory, trajectory[1:])
        )
        return _report(
            spec,
            bool(trajectory) and monotone and _finite([x, y]),
            "mechanical energy non-increasing under linear drag",
            max(0.0, energy0 - trajectory[-1]["energy"]) if trajectory else 0.0,
            trajectory,
            "explicit Euler integration of m dv/dt = -mg - k v",
        )

    # Damped/undamped harmonic oscillator: x'' = -w^2 x - gamma x'
    omega = float(spec.params.get("omega", 2.0))
    gamma = float(spec.params.get("gamma", 0.0))
    state = [float(spec.params.get("x0", 1.0)), float(spec.params.get("v0", 0.0))]

    def derivative(s: list[float]) -> list[float]:
        return [s[1], -omega * omega * s[0] - gamma * s[1]]

    def oscillator_energy(s: list[float]) -> float:
        return 0.5 * s[1] ** 2 + 0.5 * omega**2 * s[0] ** 2

    e0 = oscillator_energy(state)
    trajectory = []
    max_error = 0.0
    for step in range(spec.steps):
        state = rk4_step(state, derivative, spec.dt)
        e = oscillator_energy(state)
        if gamma == 0.0:
            max_error = max(max_error, abs(e - e0))
        if step % max(1, spec.steps // 20) == 0:
            trajectory.append(
                {"step": step, "x": round(state[0], 6), "v": round(state[1], 6), "energy": round(e, 6)}
            )
    if gamma == 0.0:
        return _report(
            spec,
            max_error < spec.tolerance and _finite(state),
            "energy conserved by an undamped oscillator (RK4)",
            max_error,
            trajectory,
            "RK4 on a linear Hamiltonian system",
        )
    return _report(
        spec,
        oscillator_energy(state) <= e0 + spec.tolerance and _finite(state),
        "energy non-increasing under viscous damping",
        0.0,
        trajectory,
        "RK4 on a damped oscillator",
    )


def _chemistry(spec: SimulationSpec) -> SimulationReport:
    k1 = float(spec.params.get("k1", 0.7))
    k2 = float(spec.params.get("k2", 0.35))
    state = [1.0, 0.0, 0.0]  # A, B, C

    def derivative(s: list[float]) -> list[float]:
        a, b, _c = s
        return [-k1 * a, k1 * a - k2 * b, k2 * b]

    trajectory, max_error = [], 0.0
    for step in range(spec.steps):
        state = rk4_step(state, derivative, spec.dt)
        total = sum(state)
        max_error = max(max_error, abs(total - 1.0))
        if step % max(1, spec.steps // 20) == 0:
            trajectory.append(
                {"step": step, "A": round(state[0], 6), "B": round(state[1], 6), "C": round(state[2], 6)}
            )
    nonnegative = all(v >= -spec.tolerance for v in state)
    return _report(
        spec,
        max_error < spec.tolerance and nonnegative,
        "total mass A+B+C conserved and concentrations non-negative",
        max_error,
        trajectory,
        "RK4 mass-action kinetics A -> B -> C",
    )


def _biology(spec: SimulationSpec) -> SimulationReport:
    beta = float(spec.params.get("beta", 0.6))
    gamma = float(spec.params.get("gamma", 0.2))
    state = [0.99, 0.01, 0.0]  # S, I, R

    def derivative(s: list[float]) -> list[float]:
        susceptible, infected, _recovered = s
        new_infections = beta * susceptible * infected
        return [-new_infections, new_infections - gamma * infected, gamma * infected]

    trajectory, max_error = [], 0.0
    for step in range(spec.steps):
        state = rk4_step(state, derivative, spec.dt)
        max_error = max(max_error, abs(sum(state) - 1.0))
        if step % max(1, spec.steps // 20) == 0:
            trajectory.append(
                {"step": step, "S": round(state[0], 6), "I": round(state[1], 6), "R": round(state[2], 6)}
            )
    nonnegative = all(v >= -spec.tolerance for v in state)
    return _report(
        spec,
        max_error < spec.tolerance and nonnegative,
        "S+I+R conserved in a closed SIR population",
        max_error,
        trajectory,
        "RK4 SIR epidemic model",
    )


def _quantum(spec: SimulationSpec) -> SimulationReport:
    """Small state-vector simulator: H, X, Z, CNOT, RX, RZ + measurement."""
    n = int(spec.params.get("qubits", 2))
    if not 1 <= n <= 8:
        raise ValueError("qubits must be in [1, 8]")
    dim = 2**n
    state = [0j] * dim
    state[0] = 1.0 + 0j
    gates = list(spec.params.get("gates", ["H:0", "CNOT:0:1"]))

    def apply_single(matrix: list[list[complex]], target: int) -> None:
        nonlocal state
        bit = 1 << (n - 1 - target)
        for i in range(dim):
            if i & bit:
                continue
            j = i | bit
            a, b = state[i], state[j]
            state[i] = matrix[0][0] * a + matrix[0][1] * b
            state[j] = matrix[1][0] * a + matrix[1][1] * b

    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    for gate in gates:
        parts = str(gate).split(":")
        op = parts[0].upper()
        if op == "H":
            apply_single([[inv_sqrt2, inv_sqrt2], [inv_sqrt2, -inv_sqrt2]], int(parts[1]))
        elif op == "X":
            apply_single([[0, 1], [1, 0]], int(parts[1]))
        elif op == "Z":
            apply_single([[1, 0], [0, -1]], int(parts[1]))
        elif op == "RX":
            theta = float(parts[2]) if len(parts) > 2 else math.pi / 2
            apply_single(
                [
                    [math.cos(theta / 2), -1j * math.sin(theta / 2)],
                    [-1j * math.sin(theta / 2), math.cos(theta / 2)],
                ],
                int(parts[1]),
            )
        elif op == "RZ":
            theta = float(parts[2]) if len(parts) > 2 else math.pi / 2
            apply_single([[cmath.exp(-1j * theta / 2), 0], [0, cmath.exp(1j * theta / 2)]], int(parts[1]))
        elif op == "CNOT":
            control, target = int(parts[1]), int(parts[2])
            cbit, tbit = 1 << (n - 1 - control), 1 << (n - 1 - target)
            for i in range(dim):
                if (i & cbit) and not (i & tbit):
                    j = i | tbit
                    state[i], state[j] = state[j], state[i]
        else:
            raise ValueError(f"unknown quantum gate {gate!r}")

    norm = sum(abs(a) ** 2 for a in state)
    probabilities = {format(i, f"0{n}b"): round(abs(a) ** 2, 6) for i, a in enumerate(state)}
    bell = n == 2 and gates == ["H:0", "CNOT:0:1"]
    bell_ok = (not bell) or (
        abs(probabilities.get("00", 0.0) - 0.5) < spec.tolerance
        and abs(probabilities.get("11", 0.0) - 0.5) < spec.tolerance
    )
    trajectory = [{"probabilities": probabilities}]
    return _report(
        spec,
        abs(norm - 1.0) < spec.tolerance and bell_ok,
        "state-vector unit norm (and Bell-state probabilities when requested)",
        abs(norm - 1.0),
        trajectory,
        f"{len(gates)} unitary gates on {n} qubits; no external quantum service",
    )


def _math(spec: SimulationSpec) -> SimulationReport:
    from nexus.domain.discovery.identities import verify_identity

    identity = str(spec.params.get("identity", "degen_eight_square"))
    result = verify_identity(identity, samples=int(spec.params.get("samples", 24)))
    return _report(
        spec,
        result.passed,
        "exact integer identity equality (zero tolerance)",
        0.0 if result.passed else 1.0,
        [{"identity": identity, "samples": result.samples, "dimension": result.dimension}],
        result.details,
    )


def _coding(spec: SimulationSpec) -> SimulationReport:
    code = str(spec.params.get("code", "def solve(x):\n    assert x > 0\n    return x\n"))
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return _report(spec, False, "valid Python syntax", 1.0, [], f"SyntaxError: {exc}")
    asserts = sum(1 for node in ast.walk(tree) if isinstance(node, ast.Assert))
    functions = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    return _report(
        spec,
        asserts > 0 and "solve" in functions,
        "scaffold parses and declares a checked solve() function",
        0.0,
        [{"functions": functions, "asserts": asserts}],
        "full execution happens in DockerSandbox.run_simulation_bundle",
    )


def _robotics(spec: SimulationSpec) -> SimulationReport:
    """2D differential-drive robot with a bounded PD controller to a goal."""
    goal_x = float(spec.params.get("goal_x", 5.0))
    goal_y = float(spec.params.get("goal_y", 3.0))
    kp = float(spec.params.get("kp", 0.8))
    kd = float(spec.params.get("kd", 0.25))
    max_speed = float(spec.params.get("max_speed", 1.5))
    wheelbase = float(spec.params.get("wheelbase", 0.5))
    x = y = heading = velocity = 0.0
    trajectory, previous_error, max_error = [], None, 0.0
    for step in range(spec.steps):
        distance = math.hypot(goal_x - x, goal_y - y)
        desired_heading = math.atan2(goal_y - y, goal_x - x)
        heading_error = math.atan2(math.sin(desired_heading - heading), math.cos(desired_heading - heading))
        derivative = 0.0 if previous_error is None else heading_error - previous_error
        previous_error = heading_error
        steering = max(-1.0, min(1.0, kp * heading_error + kd * derivative))
        velocity = max(-max_speed, min(max_speed, velocity + 0.1 * (distance - velocity)))
        heading += steering * velocity * spec.dt / wheelbase
        x += velocity * math.cos(heading) * spec.dt
        y += velocity * math.sin(heading) * spec.dt
        max_error = max(max_error, abs(velocity))
        if step % max(1, spec.steps // 20) == 0:
            trajectory.append(
                {
                    "step": step,
                    "x": round(x, 4),
                    "y": round(y, 4),
                    "heading": round(heading, 4),
                    "distance": round(distance, 4),
                }
            )
    final_distance = math.hypot(goal_x - x, goal_y - y)
    initial_distance = math.hypot(goal_x, goal_y)
    verified = (
        final_distance < initial_distance
        and max_error <= max_speed + spec.tolerance
        and _finite([x, y, heading, velocity])
    )
    return _report(
        spec,
        verified,
        "distance-to-goal decreases with bounded actuator velocity",
        final_distance,
        trajectory,
        f"virtual embodied episode: {initial_distance:.2f} -> {final_distance:.2f} m",
    )


_SOLVERS = {
    "physics": _physics,
    "chemistry": _chemistry,
    "biology": _biology,
    "quantum": _quantum,
    "math": _math,
    "coding": _coding,
    "robotics": _robotics,
}


class WorldSimulation:
    """Run deterministic, invariant-checked simulations across all domains."""

    def run(self, spec: SimulationSpec) -> SimulationReport:
        domain = spec.domain_value
        solver = _SOLVERS.get(domain)
        if solver is None:
            raise ValueError(f"unsupported simulation domain: {domain!r}")
        return solver(spec)

    def run_many(self, specs: list[SimulationSpec]) -> WorldSimulationResult:
        return WorldSimulationResult(reports=[self.run(spec) for spec in specs])

    @staticmethod
    def default_suite(steps: int = 100) -> list[SimulationSpec]:
        """One verifiable scenario per domain - the nightly smoke suite."""
        return [
            SimulationSpec("physics", "undamped oscillator", {"gamma": 0.0}, steps),
            SimulationSpec("chemistry", "mass-action A->B->C", {}, steps),
            SimulationSpec("biology", "SIR epidemic", {}, steps),
            SimulationSpec("quantum", "Bell state", {"qubits": 2, "gates": ["H:0", "CNOT:0:1"]}, 2),
            SimulationSpec("math", "Degen 1818 eight-square", {"identity": "degen_eight_square"}, 1),
            SimulationSpec("coding", "scaffold syntax", {}, 1),
            SimulationSpec("robotics", "goal seeking", {}, steps),
        ]
