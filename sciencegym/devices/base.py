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
    port_aperture_mm: float | None = None
    accepted_labware_kinds: tuple[str, ...] = ()
    door_is_motorized: bool = False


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
    tare_offset_mg: float = 0.0
    display_mass_mg: float = 0.0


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

    def check_labware_compatibility(
        self,
        labware_kind: str,
        specimen_size_m: tuple[float, float, float] | None = None,
    ) -> tuple[bool, str]:
        """Verify physical vessel-to-port geometric compatibility (e.g., 5 mm NMR tube vs 26 mm conical vial)."""
        if self.spec.accepted_labware_kinds and labware_kind not in self.spec.accepted_labware_kinds:
            return (
                False,
                f'labware_kind_incompatible:{labware_kind} not accepted by {self.spec.device_type} '
                f'(accepted={list(self.spec.accepted_labware_kinds)})',
            )
        if self.spec.port_aperture_mm is not None and specimen_size_m is not None:
            # Lateral footprint diameter in mm (for cylindrical/rectangular vertical insertion ports)
            lat_mm = max(float(specimen_size_m[0]), float(specimen_size_m[1])) * 1000.0
            # NMR bore / centrifuge rotor holes enforce strict lateral diameter <= aperture!
            if self.spec.device_type in {'nmr_spectrometer', 'centrifuge'} and lat_mm > self.spec.port_aperture_mm + 0.5:
                return (
                    False,
                    f'labware_aperture_exceeded:{labware_kind} lateral={lat_mm:.1f}mm > '
                    f'{self.spec.device_type} port_aperture={self.spec.port_aperture_mm:.1f}mm',
                )
        return True, 'ok'

    def mount_specimen(
        self,
        specimen_id: str,
        *,
        labware_kind: str | None = None,
        specimen_size_m: tuple[float, float, float] | None = None,
        strict_geometry: bool = False,
        specimen_mass_mg: float | None = None,
    ) -> dict[str, Any]:
        if self.spec.has_lid and not self.state.lid_open:
            self.state.faults.append(f'mount_while_lid_closed:{specimen_id}')
            return {'ok': False, 'error': 'Cannot mount specimen while instrument lid is closed'}
        if self.state.mounted_specimen_id is not None and self.state.mounted_specimen_id != specimen_id:
            self.state.faults.append(f'port_occupied:{self.state.mounted_specimen_id}')
            return {'ok': False, 'error': f'Port already occupied by {self.state.mounted_specimen_id}'}
        if strict_geometry and labware_kind is not None:
            ok_geo, geo_msg = self.check_labware_compatibility(labware_kind, specimen_size_m)
            if not ok_geo:
                self.state.faults.append(f'labware_geometry_mismatch:{specimen_id}:{geo_msg}')
                return {'ok': False, 'error': geo_msg}
        self.state.mounted_specimen_id = specimen_id
        if self.spec.device_type == 'analytical_balance' and specimen_mass_mg is not None:
            self.state.display_mass_mg = round(float(specimen_mass_mg) - self.state.tare_offset_mg, 3)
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
        if self.spec.device_type == 'analytical_balance':
            self.state.display_mass_mg = round(-self.state.tare_offset_mg, 3)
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

    def press_button(
        self,
        label: str,
        *,
        sim_time_s: float,
        specimen_is_reference: bool = False,
        specimen_state: Any = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        norm = label.strip().upper()
        self.state.pressed_buttons.append(norm)
        if not self.state.powered:
            return {'ok': False, 'error': 'Device is powered off'}
        if norm in {'CAL', 'CALIBRATE', 'TARE', 'ZERO', 'ALIGN'}:
            self.state.calibrated = True
            self.state.calibration_expired = False
            self.state.calibration_time_s = sim_time_s
            if self.spec.device_type == 'analytical_balance' and norm in {'TARE', 'ZERO'}:
                # Live tare links balance display directly to current pan load!
                cur_load_mg = 0.0
                if self.state.mounted_specimen_id is not None and specimen_state is not None:
                    cur_load_mg = float(getattr(specimen_state, 'total_mass_mg', lambda: 0.0)())
                self.state.tare_offset_mg = cur_load_mg
                self.state.display_mass_mg = 0.0
            receipt = {
                'kind': 'calibration',
                'device_id': self.device_id,
                'time_s': sim_time_s,
                'tare_offset_mg': self.state.tare_offset_mg if self.spec.device_type == 'analytical_balance' else None,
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
            from sciencegym.devices.sample_dynamics import synthesize_instrument_reading

            reading = synthesize_instrument_reading(
                device_id=self.device_id,
                device_type=self.spec.device_type,
                category=self.spec.category,
                specimen_id=self.state.mounted_specimen_id,
                specimen_state=specimen_state,
                parameters=self.state.parameters,
                calibrated=self.state.calibrated,
                calibration_expired=self.state.calibration_expired,
                background_valid=self.state.background_valid,
                sim_time_s=sim_time_s,
                seed=seed,
                tare_offset_mg=self.state.tare_offset_mg,
            )
            if self.spec.device_type == 'analytical_balance' and 'mass_mg' in reading:
                self.state.display_mass_mg = float(reading['mass_mg'])
            receipt = {
                'kind': 'acquisition',
                'device_id': self.device_id,
                'button': norm,
                'mounted_specimen_id': self.state.mounted_specimen_id,
                'time_s': sim_time_s,
                'parameters': dict(self.state.parameters),
                'calibrated': self.state.calibrated,
                'background_valid': self.state.background_valid,
                'signal_quality': reading['signal_quality'],
                'valid': True,
            }
            self.state.receipts.append(receipt)
            self.state.last_reading = reading
            return {'ok': True, 'receipt': receipt, 'reading': reading}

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
            'display_mass_mg': self.state.display_mass_mg if self.spec.device_type == 'analytical_balance' else None,
            'tare_offset_mg': self.state.tare_offset_mg if self.spec.device_type == 'analytical_balance' else None,
        }
