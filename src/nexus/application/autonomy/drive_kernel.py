"""DriveKernel implementation - 4 homeostatic drives with setpoints and satiation."""

from __future__ import annotations

from typing import Mapping

from nexus.domain.entities.drive import Drive, WorldState
from nexus.domain.ports.drives import DriveKernelPort


def _default_competence_drive() -> Drive:
    return Drive(
        name="competence",
        setpoint=0.85,  # 85% success rate target
        value=lambda s: (
            sum(s.verified_success_rates.values()) / max(len(s.verified_success_rates), 1)
            if s.verified_success_rates
            else 0.0
        ),
        deficiency=lambda val, setpoint: max(0.0, setpoint - val),
        satiation=1.0,
        learnability=lambda s: max(0.0, 1.0 - s.irreducible_noise),
    )


def _default_coverage_drive() -> Drive:
    return Drive(
        name="coverage",
        setpoint=10.0,  # 10 task families solved target
        value=lambda s: float(len(s.solved_task_families)),
        deficiency=lambda val, setpoint: max(0.0, 1.0 - (val / setpoint)) if setpoint > 0 else 0.0,
        satiation=1.0,
        learnability=lambda s: 1.0,
    )


def _default_cost_drive() -> Drive:
    return Drive(
        name="cost",
        setpoint=2.0,  # spend ceiling per success
        value=lambda s: s.spend_per_success,
        deficiency=lambda val, setpoint: max(0.0, (val - setpoint) / max(setpoint, 1.0)),
        satiation=1.0,
        learnability=lambda s: 1.0,
    )


def _default_uncertainty_drive() -> Drive:
    return Drive(
        name="uncertainty",
        setpoint=0.20,  # target reducible uncertainty band
        value=lambda s: s.reducible_model_error,
        deficiency=lambda val, setpoint: abs(val - setpoint),
        satiation=1.0,
        learnability=lambda s: max(0.0, 1.0 - s.irreducible_noise),  # filters noisy-TV
    )


class HomeostaticDriveKernel(DriveKernelPort):
    """
    Standard Drive Kernel (§3.1) with 4 core drives:
    - competence (success rate)
    - coverage (task families solved)
    - cost (spend per verified success)
    - uncertainty (reducible model error)
    """

    def __init__(self, drives: Mapping[str, Drive] | None = None) -> None:
        if drives is None:
            self._drives = {
                "competence": _default_competence_drive(),
                "coverage": _default_coverage_drive(),
                "cost": _default_cost_drive(),
                "uncertainty": _default_uncertainty_drive(),
            }
        else:
            self._drives = dict(drives)
        self._satiation: dict[str, float] = {k: d.satiation for k, d in self._drives.items()}

    def read_deficiencies(self, state: WorldState) -> Mapping[str, float]:
        """Compute deficiency urgencies for all drives."""
        deficiencies = {}
        for name, drive in self._drives.items():
            sat = self._satiation.get(name, 1.0)
            active_drive = Drive(
                name=drive.name,
                setpoint=drive.setpoint,
                value=drive.value,
                deficiency=drive.deficiency,
                satiation=sat,
                learnability=drive.learnability,
            )
            deficiencies[name] = active_drive.compute_deficiency(state)
        return deficiencies

    def get_satiation(self) -> Mapping[str, float]:
        return dict(self._satiation)

    def record_contribution(self, drive_name: str, contribution: float) -> None:
        """Satiation drops on contribution (diminishing urgency, rotates attention)."""
        if drive_name in self._satiation:
            decay_factor = max(0.1, 1.0 - min(contribution, 0.9))
            self._satiation[drive_name] = max(0.05, self._satiation[drive_name] * decay_factor)

    def decay_satiation(self, elapsed_seconds: float) -> None:
        """Satiation recovers toward 1.0 over time."""
        recovery_rate = 0.05 * (elapsed_seconds / 60.0)
        for k in self._satiation:
            self._satiation[k] = min(1.0, self._satiation[k] + recovery_rate)

    def get_drives(self) -> Mapping[str, Drive]:
        return dict(self._drives)
