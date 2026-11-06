"""Pure-domain scientific discovery primitives.

This package deliberately contains no I/O, no infrastructure imports and no
model calls. It holds the *verifiable* part of the discovery engine: a citable
corpus index, exact algebraic identities, formal-system ("alien math") paradigm
generators, and a complexity research programme whose conjectures are marked
open until a machine-checked proof exists.
"""

from __future__ import annotations

from nexus.domain.discovery.corpus import (
    ConceptRecord,
    CorpusIndex,
    CrossEpochLink,
    TermCluster,
    normalize_term,
)
from nexus.domain.discovery.identities import identity_catalog, verify_identity
from nexus.domain.discovery.paradigms import generate_paradigm

__all__ = [
    "ConceptRecord",
    "CorpusIndex",
    "CrossEpochLink",
    "TermCluster",
    "normalize_term",
    "identity_catalog",
    "verify_identity",
    "generate_paradigm",
]
