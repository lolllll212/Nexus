"""Beyond-binary, real-life science seed syllabus.

The brief asks for training on "real-life internet" biology, chemistry, math,
physics, and both binary and trinary logic. NEXUS cannot crawl the open internet
in this sandbox, and silently pretending otherwise would be worse than useless.
Instead this module supplies:

* an explicit, citable **syllabus** of public-domain topics and canonical
  references (``INTERNET_SYLLABUS``) that the post-board internet learner can
  fetch once outbound access and a feed are configured;
* executable ``CodingExample`` seeds with test cases for each domain, including
  Kleene three-valued logic, balanced ternary arithmetic and binary gates.

Every seed is *verifiable code*, so the auto-learner can check it before use.
"""

from __future__ import annotations

from nexus.application.training.coding_store import CodingExample

INTERNET_SYLLABUS: list[dict] = [
    {
        "domain": "biology",
        "topic": "Michaelis-Menten enzyme kinetics",
        "reference": "NCBI Bookshelf / BioConductor",
        "beyond_binary": False,
    },
    {
        "domain": "biology",
        "topic": "DNA transcription and complementarity",
        "reference": "NCBI / Biopython documentation",
        "beyond_binary": False,
    },
    {
        "domain": "chemistry",
        "topic": "first-order mass-action kinetics",
        "reference": "NIST Chemistry WebBook / OpenMM docs",
        "beyond_binary": False,
    },
    {
        "domain": "chemistry",
        "topic": "ideal gas law and stoichiometry",
        "reference": "NIST / RDKit cookbook",
        "beyond_binary": False,
    },
    {
        "domain": "mathematics",
        "topic": "Bayesian updating and conjugacy",
        "reference": "Wolfram MathWorld / SymPy docs",
        "beyond_binary": False,
    },
    {
        "domain": "mathematics",
        "topic": "composition of quadratic forms (Degen 1818)",
        "reference": "MacTutor / Hurwitz 1898",
        "beyond_binary": False,
    },
    {
        "domain": "physics",
        "topic": "projectile motion with linear drag",
        "reference": "OpenStax Physics / SciPy integrate",
        "beyond_binary": False,
    },
    {
        "domain": "physics",
        "topic": "damped harmonic oscillator",
        "reference": "OpenStax Physics / NumPy",
        "beyond_binary": False,
    },
    {
        "domain": "computer_science",
        "topic": "Boolean algebra and binary gates",
        "reference": "Shannon 1948 / IEEE",
        "beyond_binary": False,
    },
    {
        "domain": "computer_science",
        "topic": "Kleene and Łukasiewicz three-valued logic",
        "reference": "Kleene 1938 / Łukasiewicz 1920",
        "beyond_binary": True,
    },
    {
        "domain": "computer_science",
        "topic": "balanced ternary trits and the Setun",
        "reference": "Brusentsov / Moscow State University archives",
        "beyond_binary": True,
    },
    {
        "domain": "radio_frequency",
        "topic": "IQ sampling and constant-envelope modulation",
        "reference": "GNU Radio documentation",
        "beyond_binary": False,
    },
]


BEYOND_BINARY_SEEDS: list[CodingExample] = [
    CodingExample(
        task="Implement balanced ternary conversion to and from trits",
        solution='''def to_balanced_ternary(n):
    """Return trits (least significant first) using digits -1, 0, +1."""
    if n == 0:
        return [0]
    trits = []
    while n:
        remainder = n % 3
        if remainder == 2:
            remainder = -1
            n += 1
        trits.append(remainder)
        n //= 3
    return trits


def from_balanced_ternary(trits):
    return sum(t * 3 ** i for i, t in enumerate(trits))''',
        language="python",
        category="computer_science",
        difficulty="medium",
        tags=["ternary", "trit", "balanced ternary", "beyond-binary"],
        explanation="Carry on remainder 2 to represent -1. Works for negative integers without a sign bit.",
        test_cases="""for n in [-80, -7, -1, 0, 1, 2, 40, 121]:
    assert from_balanced_ternary(to_balanced_ternary(n)) == n
    assert all(t in (-1, 0, 1) for t in to_balanced_ternary(n))""",
    ),
    CodingExample(
        task="Implement Kleene three-valued logic gates",
        solution="""# Truth values: -1 = false, 0 = unknown, 1 = true
def tri_not(a):
    return -a


def tri_and(a, b):
    return min(a, b)


def tri_or(a, b):
    return max(a, b)


def truth_table(gate):
    return [(a, b, gate(a, b)) for a in (-1, 0, 1) for b in (-1, 0, 1)]""",
        language="python",
        category="computer_science",
        difficulty="easy",
        tags=["ternary", "kleene", "three-valued", "logic", "beyond-binary"],
        explanation="Kleene strong logic: AND = min, OR = max, NOT = negation over {-1,0,1}; unknown is absorbing for AND with false.",
        test_cases="""assert tri_and(1, 0) == 0
assert tri_and(-1, 0) == -1
assert tri_or(1, 0) == 1
assert tri_not(0) == 0
assert len(truth_table(tri_and)) == 9""",
    ),
    CodingExample(
        task="Implement binary logic gates and compare with tri-state gates",
        solution="""def binary_and(a, b):
    return int(bool(a) and bool(b))


def binary_or(a, b):
    return int(bool(a) or bool(b))


def binary_truth_table(gate):
    return [(a, b, gate(a, b)) for a in (0, 1) for b in (0, 1)]""",
        language="python",
        category="computer_science",
        difficulty="easy",
        tags=["binary", "boolean", "logic gate"],
        explanation="Binary gates have 4 input pairs; ternary gates have 9. The extra state represents unknown, not a third numeric value.",
        test_cases="""assert binary_and(1, 0) == 0
assert binary_or(0, 1) == 1
assert len(binary_truth_table(binary_and)) == 4""",
    ),
    CodingExample(
        task="Compute Michaelis-Menten reaction velocity",
        solution='''def michaelis_menten(substrate, vmax, km):
    """Initial velocity v = Vmax*[S]/(Km+[S])."""
    if substrate < 0 or km <= 0:
        raise ValueError("substrate must be >= 0 and Km > 0")
    return vmax * substrate / (km + substrate)''',
        language="python",
        category="biology",
        difficulty="easy",
        tags=["biology", "enzyme kinetics", "real-life"],
        explanation="Saturation kinetics: at [S] = Km the velocity is half of Vmax.",
        test_cases="""assert michaelis_menten(10, 100, 10) == 50.0
assert michaelis_menten(0, 100, 10) == 0.0
assert michaelis_menten(1e9, 100, 10) < 100.0""",
    ),
    CodingExample(
        task="Simulate first-order mass-action kinetics A -> B",
        solution="""import math


def first_order(a0, k, t):
    a = a0 * math.exp(-k * t)
    return {"A": a, "B": a0 - a}""",
        language="python",
        category="chemistry",
        difficulty="easy",
        tags=["chemistry", "kinetics", "mass conservation", "real-life"],
        explanation="Analytic solution of dA/dt = -kA with exact conservation A + B = a0.",
        test_cases="""r = first_order(1.0, 0.2, 5.0)
assert abs(r["A"] + r["B"] - 1.0) < 1e-12
assert abs(r["A"] - math.exp(-1.0)) < 1e-12""",
    ),
    CodingExample(
        task="Compute a projectile trajectory with linear drag",
        solution="""def projectile(v0, angle, dt=0.01, steps=100, g=9.81, k=0.1):
    import math
    vx, vy = v0 * math.cos(angle), v0 * math.sin(angle)
    x, y, out = 0.0, 0.0, []
    for _ in range(steps):
        vx -= k * vx * dt
        vy -= (g + k * vy) * dt
        x += vx * dt
        y += vy * dt
        if y < 0:
            break
        out.append((x, y))
    return out""",
        language="python",
        category="physics",
        difficulty="medium",
        tags=["physics", "numerical integration", "projectile", "real-life"],
        explanation="Explicit Euler integration of m dv/dt = -mg - k v; stops at ground impact.",
        test_cases="""traj = projectile(20.0, 0.8)
assert traj and all(p[1] >= 0 for p in traj)
assert traj[0][0] > 0""",
    ),
    CodingExample(
        task="Perform one Bayesian update for a Bernoulli rate",
        solution="""def bayes_update(prior, successes, trials, grid=101):
    likelihoods = []
    for i in range(grid):
        p = i / (grid - 1)
        likelihoods.append((p, prior(p) * (p ** successes) * ((1 - p) ** (trials - successes))))
    total = sum(w for _, w in likelihoods)
    return [(p, w / total) for p, w in likelihoods]""",
        language="python",
        category="mathematics",
        difficulty="medium",
        tags=["mathematics", "bayes", "probability", "real-life"],
        explanation="Discrete conjugate-free grid update; the returned posterior is normalised.",
        test_cases="""post = bayes_update(lambda p: 1.0, 3, 4, grid=11)
assert abs(sum(w for _, w in post) - 1.0) < 1e-9
assert post[8][1] > post[2][1]""",
    ),
    CodingExample(
        task="Transcribe a DNA coding strand to RNA",
        solution="""def transcribe(dna):
    table = str.maketrans("ACGTacgt", "UGCAugca")
    return dna.translate(table)""",
        language="python",
        category="biology",
        difficulty="easy",
        tags=["biology", "dna", "rna", "real-life"],
        explanation="Coding-strand transcription replaces thymine (T) with uracil (U), preserving case.",
        test_cases='''assert transcribe("ATGC") == "UACG"
assert transcribe("atgc") == "uacg"''',
    ),
]


def internet_seed_examples() -> list[CodingExample]:
    """Return a fresh copy of the beyond-binary seed examples."""
    return [CodingExample.from_dict(ex.to_dict()) for ex in BEYOND_BINARY_SEEDS]


def syllabus_by_domain() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for item in INTERNET_SYLLABUS:
        out.setdefault(item["domain"], []).append(item)
    return out
