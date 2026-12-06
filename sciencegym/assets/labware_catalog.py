"""Standardized 14-class 3D labware, specimen, and tool asset catalog for MuJoCo & OpenUSD."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class LabwareAssetSpec:
    asset_type: str
    display_name: str
    category: str  # 'vessel' | 'specimen' | 'tool'
    default_size_m: tuple[float, float, float]
    default_mass_kg: float
    default_rgba: tuple[float, float, float, float]
    friction: float
    primitive_shape: str  # 'box' | 'cylinder' | 'plate_wells' | 'beaker' | 'flask' | 'vial' | 'cuvette' | 'tool_rod' | 'pipette'
    grasp_affordance: str  # 'top_pinch' | 'side_cylinder' | 'rim_grip' | 'handle_grip'

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


LABWARE_CATALOG: dict[str, LabwareAssetSpec] = {
    'microplate_96': LabwareAssetSpec(
        'microplate_96', '96-Well Assay Microplate (SBS Standard)', 'vessel',
        (0.128, 0.085, 0.016), 0.055, (0.92, 0.94, 0.98, 0.92), 0.82, 'plate_wells', 'rim_grip',
    ),
    'beaker': LabwareAssetSpec(
        'beaker', 'Borosilicate Glass Beaker (100 mL)', 'vessel',
        (0.056, 0.056, 0.072), 0.085, (0.76, 0.88, 0.96, 0.72), 0.78, 'beaker', 'side_cylinder',
    ),
    'flask': LabwareAssetSpec(
        'flask', 'Erlenmeyer Reaction Flask (125 mL)', 'vessel',
        (0.064, 0.064, 0.095), 0.105, (0.74, 0.86, 0.95, 0.74), 0.78, 'flask', 'side_cylinder',
    ),
    'conical_vial': LabwareAssetSpec(
        'conical_vial', 'Screw-Cap Centrifuge / Reaction Vial (15 mL)', 'vessel',
        (0.026, 0.026, 0.078), 0.028, (0.86, 0.90, 0.95, 0.85), 0.84, 'vial', 'side_cylinder',
    ),
    'petri_dish': LabwareAssetSpec(
        'petri_dish', 'Cell Culture Petri Dish (90 mm)', 'vessel',
        (0.090, 0.090, 0.016), 0.032, (0.90, 0.84, 0.86, 0.78), 0.80, 'cylinder', 'rim_grip',
    ),
    'optical_cuvette': LabwareAssetSpec(
        'optical_cuvette', 'Quartz Optical Cuvette (10 mm Path)', 'vessel',
        (0.018, 0.018, 0.048), 0.022, (0.78, 0.92, 0.98, 0.70), 0.82, 'cuvette', 'top_pinch',
    ),
    'wafer_disc': LabwareAssetSpec(
        'wafer_disc', 'Semiconductor / Thin-Film Substrate Wafer', 'specimen',
        (0.065, 0.065, 0.008), 0.025, (0.34, 0.42, 0.58, 1.0), 0.85, 'cylinder', 'rim_grip',
    ),
    'coupon_plate': LabwareAssetSpec(
        'coupon_plate', 'Engineered Material / Optical Test Coupon', 'specimen',
        (0.055, 0.055, 0.016), 0.035, (0.90, 0.91, 0.94, 1.0), 0.85, 'box', 'top_pinch',
    ),
    'gold_reference': LabwareAssetSpec(
        'gold_reference', 'Diffuse Gold Optical Calibration Standard', 'specimen',
        (0.045, 0.045, 0.025), 0.040, (0.88, 0.72, 0.22, 1.0), 0.85, 'cylinder', 'top_pinch',
    ),
    'tweezers': LabwareAssetSpec(
        'tweezers', 'Precision Stainless Laboratory Tweezers', 'tool',
        (0.020, 0.140, 0.015), 0.040, (0.78, 0.80, 0.84, 1.0), 0.85, 'tool_rod', 'handle_grip',
    ),
    'micropipette': LabwareAssetSpec(
        'micropipette', 'Single-Channel Variable Micropipette (10-1000 uL)', 'tool',
        (0.028, 0.165, 0.024), 0.085, (0.20, 0.56, 0.84, 1.0), 0.85, 'pipette', 'handle_grip',
    ),
    'vacuum_pen': LabwareAssetSpec(
        'vacuum_pen', 'ESD-Safe Vacuum Wafer / Coupon Pickup Pen', 'tool',
        (0.024, 0.145, 0.020), 0.060, (0.22, 0.26, 0.32, 1.0), 0.85, 'tool_rod', 'handle_grip',
    ),
    'syringe': LabwareAssetSpec(
        'syringe', 'Precision Microfluidic Glass Syringe', 'tool',
        (0.022, 0.130, 0.022), 0.045, (0.82, 0.90, 0.94, 0.85), 0.85, 'pipette', 'handle_grip',
    ),
    'spatula': LabwareAssetSpec(
        'spatula', 'Stainless Micro-Sampling Spatula', 'tool',
        (0.018, 0.140, 0.012), 0.035, (0.76, 0.78, 0.82, 1.0), 0.85, 'tool_rod', 'handle_grip',
    ),
}


def list_labware_types() -> list[str]:
    return sorted(LABWARE_CATALOG)


def get_labware_spec(asset_type: str) -> LabwareAssetSpec:
    return LABWARE_CATALOG[asset_type]


def classify_labware_shape(object_id: str, name: str, kind: str) -> str:
    """Infer standardized 3D labware asset class from specimen/tool metadata."""
    text = f'{object_id} {name} {kind}'.lower()
    if kind == 'tool':
        if 'pipet' in text:
            return 'micropipette'
        if 'vacuum' in text or 'pen' in text:
            return 'vacuum_pen'
        if 'syring' in text:
            return 'syringe'
        if 'spatul' in text:
            return 'spatula'
        return 'tweezers'
    if 'plate' in text or '96-well' in text or 'well' in text or 'microplate' in text:
        return 'microplate_96'
    if 'gold' in text or 'reference' in text or 'standard' in text or 'calibrat' in text:
        return 'gold_reference'
    if 'cuvette' in text:
        return 'optical_cuvette'
    if 'flask' in text:
        return 'flask'
    if 'beaker' in text or 'solution' in text or 'electrolyte' in text or 'buffer' in text:
        return 'beaker'
    if 'vial' in text or 'tube' in text or 'pcr' in text or 'lysate' in text or 'serum' in text or 'sample_tube' in text:
        return 'conical_vial'
    if 'petri' in text or 'dish' in text or 'culture' in text or 'cell' in text or 'agar' in text or 'biofilm' in text:
        return 'petri_dish'
    if 'wafer' in text or 'film' in text or 'substrate' in text or 'perovskite' in text or 'chip' in text or 'disc' in text:
        return 'wafer_disc'
    return 'coupon_plate'
