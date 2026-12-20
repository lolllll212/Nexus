"""Subconscious subcortex use cases - continuous background thinking."""

from nexus.application.subcortex.dreaming.dream_session import DreamSessionResult, DreamSessionUseCase
from nexus.application.subcortex.pattern_detection import (
    PatternDetectionResult,
    PatternDetectionUseCase,
    PatternInsight,
)
from nexus.application.subcortex.synthesis import EntitySynthesisUseCase

__all__ = [
    "DreamSessionResult",
    "DreamSessionUseCase",
    "EntitySynthesisUseCase",
    "PatternDetectionResult",
    "PatternDetectionUseCase",
    "PatternInsight",
]
