"""Spectral coupling is a *measurement*, so the tests pin the numbers.

The module answers "can this change be done locally?" with the Shannon entropy
of the Schmidt spectrum of a bipartite coupling matrix, and reports the price of
truncating at a bond dimension.  The four regimes are checked against closed-form
values rather than "it returns a float":

* empty and all-zero matrices carry no coupling at all (rank 0, area law);
* a rank-1 outer product is fully disentangled (entropy 0, truncation 0);
* a dense random matrix is volume-law (truncation above ``tau``);
* a diagonal matrix's truncation error is exactly the discarded weight.

The repo-scanning half is checked on a tiny synthetic repository, so the test
does not depend on how NEXUS itself is currently shaped.
"""

from __future__ import annotations

import numpy as np
import pytest

from nexus.application.analysis.spectral import (
    Constraint,
    CouplingMatrix,
    RepoGraph,
    RepoScanner,
    build_coupling,
    entanglement_report,
    matrix_fingerprint,
    schmidt_weights,
    spectral_entropy_bits,
)

# -- the measurement ------------------------------------------------------


@pytest.mark.parametrize("matrix", [np.zeros((0, 0)), np.zeros((4, 3)), np.zeros(0)])
def test_empty_and_zero_matrices_carry_no_coupling(matrix):
    report = entanglement_report(matrix, chi_max=2)
    assert report.effective_rank == 0
    assert report.is_volume_law is False
    assert report.spectral_entropy_bits == 0.0
    assert report.truncation_error == 0.0
    assert report.saturation == 0.0
    assert schmidt_weights(matrix).size == 0


def test_rank_one_coupling_is_area_law():
    matrix = np.outer([1.0, 0.8, 0.2, 0.1], [1.0, 0.5, 0.2, 0.1])
    report = entanglement_report(matrix, chi_max=1, tau=0.15)
    assert report.spectral_entropy_bits < 1e-9
    assert report.truncation_error < 1e-9
    assert report.top_weight == pytest.approx(1.0)
    assert report.is_volume_law is False
    assert report.effective_rank == 1


def test_dense_coupling_is_volume_law():
    rng = np.random.default_rng(42)
    report = entanglement_report(rng.standard_normal((8, 8)), chi_max=2, tau=0.15)
    assert report.is_volume_law is True
    assert report.truncation_error > 0.15
    assert report.spectral_entropy_bits > 1.0
    assert report.effective_rank == 8


def test_diagonal_truncation_error_is_the_discarded_weight():
    # squared singular values 9, 4, 1 -> weights 9/14, 4/14, 1/14
    report = entanglement_report(np.diag([3.0, 2.0, 1.0]), chi_max=1)
    assert report.truncation_error == pytest.approx(5 / 14)
    assert report.top_weight == pytest.approx(9 / 14)


def test_weights_are_normalised_and_entropy_matches_the_closed_form():
    weights = schmidt_weights(np.diag([3.0, 1.0]))
    assert float(weights.sum()) == pytest.approx(1.0)
    assert weights[0] == pytest.approx(0.9)
    # two equal modes would be exactly 1 bit; 0.9/0.1 is a little less
    assert spectral_entropy_bits(np.diag([1.0, 1.0])) == pytest.approx(1.0)
    assert 0.4 < spectral_entropy_bits(np.diag([3.0, 1.0])) < 1.0


def test_entropy_ceiling_and_saturation_track_the_rank():
    report = entanglement_report(np.eye(4), chi_max=1)
    assert report.max_entropy_bits == pytest.approx(2.0)
    assert report.saturation == pytest.approx(1.0)


def test_non_finite_values_are_neutralised_rather_than_propagated():
    matrix = np.array([[np.nan, 1.0], [np.inf, 2.0]])
    report = entanglement_report(matrix, chi_max=1)
    assert np.isfinite(report.spectral_entropy_bits)
    assert np.isfinite(report.truncation_error)


def test_chi_max_below_one_is_a_programming_error():
    with pytest.raises(ValueError, match="chi_max"):
        entanglement_report(np.eye(3), chi_max=0)


def test_a_one_dimensional_matrix_is_read_as_a_single_row():
    report = entanglement_report(np.array([1.0, 2.0, 3.0]), chi_max=1)
    assert report.effective_rank == 1


def test_the_fingerprint_is_stable_and_content_sensitive():
    matrix = np.arange(12, dtype=float).reshape(3, 4)
    assert matrix_fingerprint(matrix) == matrix_fingerprint(matrix.copy())
    assert matrix_fingerprint(matrix) != matrix_fingerprint(matrix + 1.0)
    # rounding to six digits means sub-precision noise does not change identity
    assert matrix_fingerprint(matrix) == matrix_fingerprint(matrix + 1e-9)


# -- constraints and the coupling matrix ----------------------------------


def test_a_constraint_matches_by_entity_and_by_path_prefix():
    constraint = Constraint(id="ports", paths=("src/nexus/domain/ports",))
    assert constraint.matches("src/nexus/domain/ports/ledger.py::LedgerScope")
    assert not constraint.matches("src/nexus/domain/value_objects/x.py::Y")

    whole = Constraint(id="all", paths=(".",))
    assert whole.matches("anything/at/all.py::f")

    named = Constraint(id="named", entities=("src/a.py::f",))
    assert named.matches("src/a.py::f")
    assert not named.matches("src/a.py::g")


def test_the_coupling_matrix_validates_its_own_shape():
    matrix = np.zeros((2, 2))
    with pytest.raises(ValueError, match="does not match"):
        CouplingMatrix(matrix=matrix, rows=("a",), cols=("x", "y"))


def test_matrix_helpers_report_density_and_top_weights():
    matrix = np.array([[2.0, 0.0], [0.0, 0.0]])
    coupling = CouplingMatrix(matrix=matrix, rows=("a", "b"), cols=("x", "y"))
    assert coupling.density() == pytest.approx(0.25)
    assert coupling.top_rows() == [("a", 2.0)]
    assert coupling.top_cols() == [("x", 2.0)]
    with pytest.raises(KeyError):
        coupling.top_rows("missing")


# -- repo scanning --------------------------------------------------------


@pytest.fixture()
def tiny_repo(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "core.py").write_text(
        "def helper(value):\n    return value + 1\n\n\ndef run(value):\n    return helper(value)\n",
        encoding="utf-8",
    )
    (tmp_path / "pkg" / "consumer.py").write_text(
        "from pkg.core import run\n\n\ndef entry(value):\n    return run(value)\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_core.py").write_text(
        "from pkg.core import run\n\n\ndef test_run():\n    assert run(1) == 2\n",
        encoding="utf-8",
    )
    return tmp_path


def test_the_scanner_builds_an_import_and_call_graph(tiny_repo):
    graph = RepoScanner(tiny_repo).scan()
    assert isinstance(graph, RepoGraph)
    assert set(graph.modules) == {
        "pkg/__init__.py",
        "pkg/core.py",
        "pkg/consumer.py",
        "tests/test_core.py",
    }
    assert "pkg/core.py" in graph.modules["pkg/consumer.py"].imports
    # consumer.entry -> core.run is a call edge, not just an import edge
    assert "pkg/core.py::run" in graph.edges["pkg/consumer.py::entry"]
    assert graph.fan_in("pkg/core.py::run") >= 1
    assert graph.dependents("pkg/core.py::run")["pkg/core.py::helper"] == 1


def test_a_syntax_error_is_recorded_not_raised(tiny_repo):
    (tiny_repo / "pkg" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    graph = RepoScanner(tiny_repo).scan()
    assert graph.modules["pkg/broken.py"].syntax_error is not None


def test_coupling_projects_the_graph_onto_constraint_columns(tiny_repo):
    graph = RepoScanner(tiny_repo).scan()
    matrix = graph.coupling([Constraint(id="pkg", paths=("pkg",)), Constraint(id="tests", paths=("tests",))])
    assert isinstance(matrix, CouplingMatrix)
    assert matrix.matrix.shape == (len(graph.entities), 2)
    assert matrix.cols == ("pkg", "tests")
    assert matrix.meta["files"] == 4
    assert matrix.meta["truncated"] is False
    assert 0.0 < matrix.density() <= 1.0
    summary = matrix.summary()
    assert "entities" in summary and "constraints" in summary
    assert "area-law" in summary or "VOLUME-LAW" in summary


def test_an_unconstrained_graph_still_produces_one_whole_repo_column(tiny_repo):
    graph = RepoScanner(tiny_repo).scan()
    matrix = graph.coupling()
    assert matrix.cols == ("constraint:all",)
    assert matrix.matrix.shape == (len(graph.entities), 1)


def test_scanning_is_bounded_and_reports_truncation(tiny_repo):
    for index in range(6):
        (tiny_repo / "pkg" / f"extra_{index}.py").write_text("x = 1\n", encoding="utf-8")
    graph = RepoScanner(tiny_repo, max_files=3, max_entities=4).scan()
    assert graph.truncated is True
    assert len(graph.modules) == 3
    assert len(graph.entities) <= 4


def test_build_coupling_needs_no_scanner_when_the_graph_is_supplied(tiny_repo):
    graph = RepoGraph(
        root=tiny_repo,
        modules={},
        edges={"src/a.py::f": {"src/b.py::g": 2}},
        entities=("src/a.py::f", "src/b.py::g"),
    )
    matrix = build_coupling(graph, [Constraint(id="all", paths=(".",))])
    # in-scope entities get the 1.0 membership weight plus their in/out edges
    assert matrix.matrix.sum() > 0.0
    assert matrix.meta["dependencies"] == 1
