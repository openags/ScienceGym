"""Modular laboratory instrument digital twin base classes."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DeviceSpec:
    """Static hardware & interface blueprint for a reusable laboratory instrument."""
    device_type: str
    display_name: str
    category: str  # 'spectroscopy' | 'microscopy' | 'liquid_handling' | 'thermal' | 'mechanical' | 'fabrication' | 'workbench'
    size_m: tuple[float, float, float]
    color_rgba: tuple[float, float, float, float]
    has_lid: bool = True
    lid_open_angle_rad: float = 1.25
    requires_closed_lid_to_run: bool = True
    requires_calibration: bool = False
    requires_background_before_sample: bool = False
    default_buttons: tuple[str, ...] = ('START', 'STOP')
    default_process_duration_s: float = 4.0
    port_local_offset_m: tuple[float, float, float] = (0.0, 0.0, 0.05)
    friction: float = 0.80


@dataclass
class DeviceState:
    """Live runtime state of one laboratory instrument instance."""
    powered: bool = True
    lid_open: bool = False
    lid_angle_rad: float = 0.0
    mounted_specimen_id: str | None = None
    calibrated: bool = False
    calibration_time_s: float | None = None
    calibration_expired: bool = False
    background_valid: bool = False
    background_config_id: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    pressed_buttons: list[str] = field(default_factory=list)
    receipts: list[dict[str, Any]] = field(default_factory=list)
    faults: list[str] = field(default_factory=list)
    last_reading: dict[str, Any] | None = None


class DeviceTwin:
    """Executable digital twin enforcing physical & scientific instrument constraints."""

    def __init__(self, device_id: str, spec: DeviceSpec):
        self.device_id = device_id
        self.spec = spec
        self.state = DeviceState(
            calibrated=not spec.requires_calibration,
            background_valid=not spec.requires_background_before_sample,
        )

    def reset(self) -> None:
        self.state = DeviceState(
            calibrated=not self.spec.requires_calibration,
            background_valid=not self.spec.requires_background_before_sample,
        )

    def open_lid(self) -> dict[str, Any]:
        if not self.spec.has_lid:
            return {'ok': True, 'note': 'no_lid'}
        self.state.lid_open = True
        self.state.lid_angle_rad = self.spec.lid_open_angle_rad
        return {'ok': True, 'lid_open': True, 'lid_angle_rad': self.state.lid_angle_rad}

    def close_lid(self) -> dict[str, Any]:
        if not self.spec.has_lid:
            return {'ok': True, 'note': 'no_lid'}
        self.state.lid_open = False
        self.state.lid_angle_rad = 0.0
        return {'ok': True, 'lid_open': False, 'lid_angle_rad': 0.0}

    def mount_specimen(self, specimen_id: str) -> dict[str, Any]:
        if self.spec.has_lid and not self.state.lid_open:
            self.state.faults.append(f'mount_while_lid_closed:{specimen_id}')
            return {'ok': False, 'error': 'Cannot mount specimen while instrument lid is closed'}
        if self.state.mounted_specimen_id is not None and self.state.mounted_specimen_id != specimen_id:
            self.state.faults.append(f'port_occupied:{self.state.mounted_specimen_id}')
            return {'ok': False, 'error': f'Port already occupied by {self.state.mounted_specimen_id}'}
        self.state.mounted_specimen_id = specimen_id
        return {'ok': True, 'mounted_specimen_id': specimen_id}

    def unmount_specimen(self, specimen_id: str | None = None) -> dict[str, Any]:
        if self.spec.has_lid and not self.state.lid_open:
            self.state.faults.append('unmount_while_lid_closed')
            return {'ok': False, 'error': 'Cannot unmount specimen while instrument lid is closed'}
        cur = self.state.mounted_specimen_id
        if cur is None:
            return {'ok': False, 'error': 'Port is already empty'}
        if specimen_id is not None and cur != specimen_id:
            return {'ok': False, 'error': f'Expected {specimen_id}, but {cur} is mounted'}
        self.state.mounted_specimen_id = None
        return {'ok': True, 'unmounted_specimen_id': cur}

    def set_parameter(self, key: str, value: Any) -> dict[str, Any]:
        prev = self.state.parameters.get(key)
        self.state.parameters[key] = value
        # Changing optical/measurement hardware configuration invalidates prior background!
        if (
            self.spec.requires_background_before_sample
            and key not in {'protocol_op', 'label', 'note'}
            and prev is not None
            and prev != value
        ):
            self.state.background_valid = False
        return {'ok': True, 'parameters': dict(self.state.parameters)}

    def invalidate_calibration(self, reason: str = 'interruption_drift') -> None:
        self.state.calibrated = False
        self.state.calibration_expired = True
        if self.spec.requires_background_before_sample:
            self.state.background_valid = False
        self.state.faults.append(f'calibration_invalidated:{reason}')

    def press_button(self, label: str, *, sim_time_s: float, specimen_is_reference: bool = False) -> dict[str, Any]:
        norm = label.strip().upper()
        self.state.pressed_buttons.append(norm)
        if not self.state.powered:
            return {'ok': False, 'error': 'Device is powered off'}
        if norm in {'CAL', 'CALIBRATE', 'TARE', 'ZERO', 'ALIGN'}:
            self.state.calibrated = True
            self.state.calibration_expired = False
            self.state.calibration_time_s = sim_time_s
            receipt = {
                'kind': 'calibration',
                'device_id': self.device_id,
                'time_s': sim_time_s,
                'valid': True,
            }
            self.state.receipts.append(receipt)
            return {'ok': True, 'receipt': receipt}

        if norm in {'BACKGROUND', 'REF', 'BASELINE'}:
            if self.spec.has_lid and self.spec.requires_closed_lid_to_run and self.state.lid_open:
                self.state.faults.append('background_with_open_lid')
                return {'ok': False, 'error': 'Lid must be closed to acquire background'}
            if self.state.mounted_specimen_id is not None and not specimen_is_reference:
                self.state.faults.append('background_with_non_reference')
                return {'ok': False, 'error': 'Background requires reference standard or empty reference beam'}
            self.state.background_valid = True
            self.state.background_config_id = str(sorted(self.state.parameters.items()))
            receipt = {
                'kind': 'background',
                'device_id': self.device_id,
                'mounted_specimen_id': self.state.mounted_specimen_id,
                'time_s': sim_time_s,
                'valid': True,
            }
            self.state.receipts.append(receipt)
            return {'ok': True, 'receipt': receipt}

        if norm in {'SAMPLE', 'START', 'RUN', 'ACQUIRE', 'CAPTURE', 'ENTER', 'OK / ENTER'}:
            if self.spec.has_lid and self.spec.requires_closed_lid_to_run and self.state.lid_open:
                self.state.faults.append('run_with_open_lid')
                return {'ok': False, 'error': 'Instrument lid must be closed before running'}
            if self.spec.requires_calibration and not self.state.calibrated:
                self.state.faults.append('run_without_calibration')
                return {'ok': False, 'error': 'Instrument requires valid calibration before acquisition'}
            if self.spec.requires_background_before_sample and not self.state.background_valid:
                self.state.faults.append('sample_without_valid_background')
                return {'ok': False, 'error': 'Valid background receipt required before sample acquisition'}
            receipt = {
                'kind': 'acquisition',
                'device_id': self.device_id,
                'button': norm,
                'mounted_specimen_id': self.state.mounted_specimen_id,
                'time_s': sim_time_s,
                'parameters': dict(self.state.parameters),
                'calibrated': self.state.calibrated,
                'background_valid': self.state.background_valid,
                'valid': True,
            }
            self.state.receipts.append(receipt)
            self.state.last_reading = {
                'device_id': self.device_id,
                'specimen_id': self.state.mounted_specimen_id,
                'time_s': sim_time_s,
                'status': 'complete',
                'signal_quality': 'nominal',
            }
            return {'ok': True, 'receipt': receipt}

        return {'ok': True, 'button': norm}

    def public_observation(self) -> dict[str, Any]:
        """Actor-visible panel telemetry (never exposes hidden evaluator verdicts)."""
        return {
            'device_id': self.device_id,
            'device_type': self.spec.device_type,
            'powered': self.state.powered,
            'lid_open': self.state.lid_open,
            'calibrated': self.state.calibrated,
            'background_valid': self.state.background_valid,
            'port_occupied': self.state.mounted_specimen_id is not None,
            'parameters': dict(self.state.parameters),
            'last_reading': self.state.last_reading,
        }
