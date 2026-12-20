"""Standardized 20-class 3D labware, specimen, fixture, and tool asset catalog for MuJoCo & OpenUSD."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
from typing import Any


def _labware_mesh_roots() -> list[Path]:
    roots: list[Path] = []
    env_dir = os.environ.get('SCIENCEGYM_LAB_MESHES')
    if env_dir:
        roots.append(Path(env_dir) / 'labware')
    roots.append(Path(r'F:\ScienceGym_hub\lab_meshes_extracted\labware'))
    roots.append(Path('/home/amax/data/media/xyl_ps/scigym/lab_meshes_extracted/labware'))
    return roots


def load_labware_asset_contract(kind: str) -> dict[str, Any] | None:
    """Load optional multi-part 3D CAD contract (`sciencegym.labware_asset.v1`) for a labware/tool/fixture kind."""
    roots = _labware_mesh_roots()
    builds = os.environ.get('SCIENCEGYM_ASSET_BUILD_ROOT')
    if builds and kind in LABWARE_VARIANTS:
        roots.insert(0, Path(builds) / LABWARE_VARIANTS[kind][1] / 'lab_meshes_extracted' / 'labware')
    for root in roots:
        manifest = root / kind / 'asset.json'
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding='utf-8'))
                if data.get('schema') == 'sciencegym.labware_asset.v1' and data.get('submeshes'):
                    data['_mesh_root'] = str(root.parent)
                    return data
            except Exception:
                continue
    return None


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
    'microtube_1_5ml': LabwareAssetSpec(
        'microtube_1_5ml', 'Eppendorf 1.5 mL Safe-Lock Microcentrifuge Tube (11 mm OD)', 'vessel',
        (0.011, 0.011, 0.040), 0.003, (0.90, 0.93, 0.97, 0.82), 0.84, 'vial', 'top_pinch',
    ),
    'nmr_tube': LabwareAssetSpec(
        'nmr_tube', '5 mm Borosilicate NMR Sample Tube (Wilmad Standard)', 'vessel',
        (0.005, 0.005, 0.178), 0.008, (0.82, 0.92, 0.98, 0.72), 0.82, 'vial', 'top_pinch',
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
    'sample_tray_box': LabwareAssetSpec(
        'sample_tray_box', 'ESD-Safe 2x2 Sample Coupon Storage Box & Carrier Tray', 'fixture',
        (0.110, 0.110, 0.022), 0.120, (0.18, 0.22, 0.28, 1.0), 0.86, 'box', 'rim_grip',
    ),
    'sample_retaining_ring': LabwareAssetSpec(
        'sample_retaining_ring', 'PIKE IntegratIR Optical Port Sample Retaining Ring', 'fixture',
        (0.058, 0.058, 0.010), 0.042, (0.14, 0.16, 0.20, 1.0), 0.86, 'cylinder', 'rim_grip',
    ),
    'sample_clamp_clip': LabwareAssetSpec(
        'sample_clamp_clip', 'Spring-Loaded Optical Sample Hold-Down Clamp', 'fixture',
        (0.042, 0.026, 0.014), 0.028, (0.76, 0.80, 0.84, 1.0), 0.85, 'box', 'top_pinch',
    ),
    'optical_cleaning_kit': LabwareAssetSpec(
        'optical_cleaning_kit', 'Cleanroom Optics N2 Dust Blower & Lens-Purge Tool', 'tool',
        (0.028, 0.130, 0.028), 0.055, (0.20, 0.26, 0.34, 1.0), 0.85, 'tool_rod', 'handle_grip',
    ),
    # --- Wave A Small Interactive Pack 2 (+9 Census High-Frequency Labware/Tools/Fixtures) ---
    'pipette_tip_box': LabwareAssetSpec(
        'pipette_tip_box', '96-Tip Filtered 200 uL Pipette Tip Rack (Gilson/Eppendorf)', 'consumable',
        (0.125, 0.085, 0.068), 0.180, (0.16, 0.44, 0.78, 0.92), 0.84, 'box', 'side_pinch',
    ),
    'magnetic_stir_bar': LabwareAssetSpec(
        'magnetic_stir_bar', 'Octagonal PTFE Magnetic Stir Bar (Bel-Art Spinbar 30x8 mm)', 'consumable',
        (0.008, 0.030, 0.008), 0.006, (0.96, 0.97, 0.98, 1.0), 0.75, 'cylinder', 'top_pinch',
    ),
    'ito_substrate': LabwareAssetSpec(
        'ito_substrate', '25x25 mm Patterned ITO/FTO Glass Solar/OLED Substrate', 'substrate',
        (0.025, 0.025, 0.004), 0.006, (0.42, 0.76, 0.88, 0.88), 0.88, 'box', 'edge_pinch',
    ),
    'shadow_mask': LabwareAssetSpec(
        'shadow_mask', 'CNC 304-SS 8-Pixel Evaporation Shadow Mask Plate', 'fixture',
        (0.060, 0.060, 0.004), 0.055, (0.76, 0.79, 0.83, 1.0), 0.86, 'box', 'edge_pinch',
    ),
    'tem_grid_box': LabwareAssetSpec(
        'tem_grid_box', 'Ted Pella 50-Slot Diamond TEM Copper/Gold Grid Storage Box', 'fixture',
        (0.078, 0.048, 0.012), 0.045, (0.14, 0.36, 0.78, 1.0), 0.85, 'box', 'side_pinch',
    ),
    'ptfe_autoclave_liner': LabwareAssetSpec(
        'ptfe_autoclave_liner', 'Parr 4749 Thick-Walled Virgin PTFE Hydrothermal Liner Cup', 'vessel',
        (0.056, 0.056, 0.072), 0.085, (0.96, 0.97, 0.98, 1.0), 0.80, 'cylinder', 'rim_grip',
    ),
    'alumina_crucible': LabwareAssetSpec(
        'alumina_crucible', 'CoorsTek 99.8% Sintered Al2O3 Ceramic Calcination Crucible', 'vessel',
        (0.044, 0.044, 0.038), 0.062, (0.94, 0.92, 0.86, 1.0), 0.86, 'cylinder', 'rim_grip',
    ),
    'doctor_blade': LabwareAssetSpec(
        'doctor_blade', 'MTI/Zehntner Adjustable Micrometer Blade Coater Applicator', 'tool',
        (0.110, 0.036, 0.028), 0.240, (0.78, 0.81, 0.85, 1.0), 0.85, 'box', 'handle_grip',
    ),
    'n2_blow_gun': LabwareAssetSpec(
        'n2_blow_gun', 'Cleanroom Anodized Nitrogen Drying Blow Gun', 'tool',
        (0.032, 0.165, 0.115), 0.210, (0.12, 0.38, 0.78, 1.0), 0.85, 'tool_rod', 'handle_grip',
    ),
}


def list_labware_types() -> list[str]:
    return sorted(LABWARE_CATALOG)


# Mechanical variants keep the parent kind for device compatibility and volume limits.
LABWARE_VARIANTS = {
    'malvern_dts0012': ('optical_cuvette', 'malvern_zetasizer_ultra_v1',
                        'Malvern DTS0012', (.012, .012, .045), .00218),
    'magritek_spinsolve_tube_holder': ('nmr_tube', 'spinsolve80_nmr_v1',
                                       'Magritek Spinsolve tube and holder', (.024, .024, .225), .0125),
}


def get_labware_spec(asset_type: str, variant: str | None = None) -> LabwareAssetSpec:
    if variant is None:
        if asset_type not in LABWARE_VARIANTS:
            return LABWARE_CATALOG[asset_type]
        variant = asset_type
        asset_type = LABWARE_VARIANTS[variant][0]
    if variant not in LABWARE_VARIANTS or LABWARE_VARIANTS[variant][0] != asset_type:
        raise ValueError(f'Invalid labware variant {variant!r} for {asset_type!r}')
    _, _, label, size, mass = LABWARE_VARIANTS[variant]
    return replace(LABWARE_CATALOG[asset_type], asset_type=variant, display_name=label,
                   default_size_m=size, default_mass_kg=mass, friction=1.)


def classify_labware_shape(object_id: str, name: str, kind: str) -> str:
    """Infer standardized 3D labware asset class from specimen/tool metadata."""
    if kind in LABWARE_CATALOG:
        return kind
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
        if 'doctor' in text or 'blade' in text or 'applicator' in text:
            return 'doctor_blade'
        if 'blow_gun' in text or 'blow gun' in text or 'n2 gun' in text or 'nitrogen gun' in text:
            return 'n2_blow_gun'
        if 'clean' in text or 'blower' in text or 'wipe' in text:
            return 'optical_cleaning_kit'
        return 'tweezers'
    if 'tip_box' in text or 'tip rack' in text or 'pipette tip' in text:
        return 'pipette_tip_box'
    if 'stir_bar' in text or 'stir bar' in text or 'spinbar' in text:
        return 'magnetic_stir_bar'
    if 'shadow_mask' in text or 'shadow mask' in text or 'evaporation mask' in text:
        return 'shadow_mask'
    if 'tem_grid' in text or 'tem grid' in text or 'grid_box' in text or 'copper grid' in text:
        return 'tem_grid_box'
    if 'autoclave_liner' in text or 'ptfe liner' in text or 'teflon liner' in text:
        return 'ptfe_autoclave_liner'
    if 'crucible' in text or 'alumina boat' in text:
        return 'alumina_crucible'
    if 'ito' in text or 'fto' in text:
        return 'ito_substrate'
    if 'tray' in text or 'sample_box' in text or 'carrier_box' in text:
        return 'sample_tray_box'
    if 'retaining_ring' in text or 'aperture_ring' in text or 'port_ring' in text:
        return 'sample_retaining_ring'
    if 'clamp' in text or 'clip' in text:
        return 'sample_clamp_clip'
    if 'coupon' in text:
        return 'coupon_plate'
    if 'nmr' in text or '5 mm tube' in text or '5mm tube' in text:
        return 'nmr_tube'
    if 'microtube' in text or 'eppendorf' in text or 'microcentrifuge' in text or '1.5 ml' in text or 'pcr' in text:
        return 'microtube_1_5ml'
    if '96-well' in text or 'well_plate' in text or 'microplate' in text or 'plate' in text:
        return 'microplate_96'
    if 'gold' in text or 'reference' in text or 'standard' in text or 'calibrat' in text:
        return 'gold_reference'
    if 'cuvette' in text:
        return 'optical_cuvette'
    if 'flask' in text:
        return 'flask'
    if 'beaker' in text or 'solution' in text or 'electrolyte' in text or 'buffer' in text:
        return 'beaker'
    if 'vial' in text or 'tube' in text or 'lysate' in text or 'serum' in text or 'sample_tube' in text:
        return 'conical_vial'
    if 'petri' in text or 'dish' in text or 'culture' in text or 'cell' in text or 'agar' in text or 'biofilm' in text:
        return 'petri_dish'
    if 'wafer' in text or 'film' in text or 'substrate' in text or 'perovskite' in text or 'chip' in text or 'disc' in text:
        return 'wafer_disc'
    return 'coupon_plate'
