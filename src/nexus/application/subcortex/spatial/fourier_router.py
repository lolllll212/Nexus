"""
FourierRouterUseCase - spatial-frequency routing along hex axes.

Signals (concept activations, memory density) are laid out on a hex grid and
decomposed along the three 120-degree lattice axes. The axis carrying the most
spatial-frequency energy is the dominant "direction of change" - used to route
attention or dispatch work along that dimension.
"""

from __future__ import annotations

from dataclasses import dataclass

from nexus.domain.value_objects.hex_fourier import HexSpectrum, hex_fourier_transform
from nexus.domain.value_objects.hex_grid import HexCoord


@dataclass
class RoutingResult:
    dominant_axis: str
    spectrum: HexSpectrum
    axis_energy: dict[str, float]


class FourierRouterUseCase:
    """Routes signals by the direction of their spatial-frequency energy."""

    def route(self, signal: dict[HexCoord, float]) -> RoutingResult:
        spectrum = hex_fourier_transform(signal)
        axis_energy = {name: axis.total_energy for name, axis in spectrum.axes.items()}
        return RoutingResult(dominant_axis=spectrum.dominant_axis, spectrum=spectrum, axis_energy=axis_energy)

    def dominant_frequencies(self, signal: dict[HexCoord, float]) -> dict[str, int]:
        spectrum = hex_fourier_transform(signal)
        return {name: axis.dominant_frequency for name, axis in spectrum.axes.items()}

    def route_labels(self, placements: dict[str, HexCoord], weights: dict[str, float]) -> RoutingResult:
        """Build a signal from labelled hex placements and route it."""
        signal = {coord: weights.get(label, 1.0) for label, coord in placements.items()}
        return self.route(signal)


NEURAL_MODULE = "fourier_router"


def module_signature() -> dict:
    return {
        "name": NEURAL_MODULE,
        "role": "hex-axis spectral routing of activation patterns",
        "input": "label -> HexCoord placements + weights",
        "output": "RoutingResult",
        "fast_learning": True,
    }


def text_to_placements(text: str, count: int = 4) -> tuple[dict[str, HexCoord], dict[str, float]]:
    """Lay an arbitrary subject's text out on the hex grid (deterministic)."""
    import hashlib

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    placements = {
        f"token-{i}": HexCoord(q=int(digest[i * 2], 16) % 5, r=int(digest[i * 2 + 1], 16) % 5)
        for i in range(min(count, 8))
    }
    weights = {label: 1.0 + int(digest[i * 2], 16) / 15.0 for i, label in enumerate(placements)}
    return placements, weights


setattr(FourierRouterUseCase, "module_signature", staticmethod(module_signature))
