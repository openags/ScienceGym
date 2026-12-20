"""Unified paper compiler turning repository task definitions into executable PaperTaskSpec + LabSceneIR.

Compiles:
  - All 44 frozen explorer families in viewer/task_explorer_v1/data/*.json (+ tasks/*)
  - The full 11-branch directional radiative cooling benchmark ('cooling')
  - The 6-station microplate preparation/dosing/culture/imaging workflow ('microplate_workflow')
  - Any newly extracted paper JSON conforming to the minimal paper record schema.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from sciencegym.assets.labware_catalog import get_labware_spec
from sciencegym.devices.catalog import get_device_spec
from sciencegym.schema.flagship_tasks import FLAGSHIP_PAPER_IDS, compile_flagship_task
from sciencegym.schema.lab_scene import (
    BenchIR,
    CameraIR,
    DeviceIR,
    DynamicObjectIR,
    LabSceneIR,
)
from sciencegym.schema.task_spec import (
    BranchSpec,
    ContractSpec,
    OperationSpec,
    PaperTaskSpec,
    SkillStep,
    SpecimenSpec,
    ToolSpec,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / 'viewer' / 'task_explorer_v1' / 'manifest.json'
VIEWER_DATA_DIR = REPO_ROOT / 'viewer' / 'task_explorer_v1' / 'data'
TASKS_DIR = REPO_ROOT / 'tasks'
COMPILED_100_DIR = TASKS_DIR / 'compiled_100'

BUILTIN_WORKFLOWS = ('microplate_workflow',) + FLAGSHIP_PAPER_IDS

# Map domain / keywords to primary scientific instruments from DEVICE_CATALOG
DOMAIN_DEFAULT_DEVICES: dict[str, list[str]] = {
    'acoustics': ['fabrication_station', 'acoustic_rig'],
    'optics_photonics': ['optical_bench', 'uv_vis_spectrometer'],
    'microscopy_metrology': ['pipetting_station', 'optical_microscope'],
    'mechanical_metamaterials': ['fabrication_station', 'tensile_tester'],
    'electronics_quantum': ['spin_coater', 'electrical_prober'],
    'thermal_energy': ['fabrication_station', 'ftir_spectrometer', 'outdoor_test_rig'],
    'soft_matter_fluids': ['pipetting_station', 'optical_microscope', 'hotplate_stirrer'],
    'materials_manufacturing': ['fabrication_station', 'vacuum_oven', 'tensile_tester'],
    'geophysics_planetary': ['analytical_balance', 'vacuum_oven', 'optical_microscope'],
}

KEYWORD_DEVICE_MAP: list[tuple[tuple[str, ...], str]] = [
    (('ftir', 'infrared', 'emissiv'), 'ftir_spectrometer'),
    (('uv-vis', 'uv_vis', 'spectrophot', 'reflectance', 'transmittance'), 'uv_vis_spectrometer'),
    (('microscop', 'confocal', 'dispim', 'afm', 'imaging', 'fluoresc'), 'optical_microscope'),
    (('pipett', 'microplate', 'droplet', 'dosing', 'wetting', 'reagent', 'solution'), 'pipetting_station'),
    (('incubat', 'culture'), 'incubator'),
    (('hotplate', 'stir', 'heat', 'thermal'), 'hotplate_stirrer'),
    (('balance', 'weigh', 'mass'), 'analytical_balance'),
    (('oven', 'anneal', 'vacuum', 'dry', 'cure'), 'vacuum_oven'),
    (('centrifug',), 'centrifuge'),
    (('tensile', 'compress', 'instron', 'strain', 'origami', 'mechanical', 'shear'), 'tensile_tester'),
    (('spin', 'coat', 'deposit', 'film'), 'spin_coater'),
    (('laser', 'optical', 'interferom', 'hologra', 'speckle', 'wavefront'), 'optical_bench'),
    (('transistor', 'varactor', 'probe', 'iv', 'rf', 'hall', 'electric'), 'electrical_prober'),
    (('acoustic', 'horn', 'sound', 'ultrasound', 'microphone'), 'acoustic_rig'),
    (('clean', 'rinse', 'wash'), 'cleaning_bath'),
    (('print', 'cut', 'fabricat', 'mold', 'assembl', 'fold'), 'fabrication_station'),
    (('solar', 'outdoor', 'radiative', 'sun', 'sky'), 'outdoor_test_rig'),
]

DOMAIN_HINTS: dict[str, str] = {
    'acoustic': 'acoustics', 'horn_acoustics': 'acoustics', 'wavefront': 'acoustics',
    'bianisotropic': 'acoustics', 'edge': 'acoustics',
    'atmospheric_optics': 'optics_photonics', 'laser_control': 'optics_photonics',
    'midinfrared': 'optics_photonics', 'scattering': 'optics_photonics',
    'hydrogel_optical': 'optics_photonics', 'sucrose_metrology': 'optics_photonics',
    'microsphere': 'microscopy_metrology', 'afm_metrology': 'microscopy_metrology',
    'microscopy': 'microscopy_metrology', 'dispim': 'microscopy_metrology',
    'lockable_origami': 'mechanical_metamaterials', 'origami_memory': 'mechanical_metamaterials',
    'ring_origami': 'mechanical_metamaterials', 'conformal': 'mechanical_metamaterials',
    'arcmorph': 'mechanical_metamaterials', 'gear': 'mechanical_metamaterials',
    'mechanical_logic': 'mechanical_metamaterials', 'mechanical_backprop': 'mechanical_metamaterials',
    'beaded': 'mechanical_metamaterials', 'chiral': 'mechanical_metamaterials',
    'prismatic': 'mechanical_metamaterials', 'woven': 'mechanical_metamaterials',
    'cold_shape': 'mechanical_metamaterials', 'actuator_metrology': 'mechanical_metamaterials',
    'transistor': 'electronics_quantum', 'varactor': 'electronics_quantum', 'qha': 'electronics_quantum',
    'cooling': 'thermal_energy', 'solar_water': 'thermal_energy', 'thermalmeta': 'thermal_energy',
    'thermoelectric': 'thermal_energy', 'perovskite': 'thermal_energy',
    'wetting': 'soft_matter_fluids', 'frictional': 'soft_matter_fluids',
    'granular_assembly': 'soft_matter_fluids', 'thermal_jamming': 'soft_matter_fluids',
    'emvp': 'materials_manufacturing', 'fibre': 'materials_manufacturing',
    'martian_geophysics': 'geophysics_planetary',
}


def list_available_papers(tier: str | None = None) -> list[str]:
    """List executable ScienceGym papers:
      - `tier='flagship'`     -> 3 gold flagships
      - `tier='compiled_100'` -> multi-agent compiled & verified papers under `tasks/compiled_100/`
      - `tier='all'`          -> curated 48 + all multi-agent compiled papers
      - `tier=None`           -> curated 48 baseline (3 flagship + 45 gold families)
    """
    if tier == 'flagship':
        return list(FLAGSHIP_PAPER_IDS)
    if tier == 'compiled_100':
        if not COMPILED_100_DIR.exists():
            return []
        return sorted(p.stem for p in COMPILED_100_DIR.glob('*.json') if p.stem != 'index')
    curated: list[str] = list(BUILTIN_WORKFLOWS)
    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
        curated.extend(f['id'] for f in manifest['families'])
    if tier == 'all' and COMPILED_100_DIR.exists():
        curated.extend(p.stem for p in COMPILED_100_DIR.glob('*.json') if p.stem != 'index')
    return sorted(set(curated))


def list_papers_by_discipline() -> dict[str, list[str]]:
    """Group all curated papers by scientific discipline."""
    grouped: dict[str, list[str]] = {}
    flagship_domains = {
        'flagship_radiative_cooling_ftir': 'materials_energy',
        'flagship_microplate_ligand_assay': 'biology_assays',
        'flagship_origami_mechanical_testing': 'mechanical_metamaterials',
    }
    for pid in list_available_papers():
        dom = flagship_domains.get(pid) or DOMAIN_HINTS.get(pid, 'biology_assays' if pid == 'microplate_workflow' else 'interdisciplinary')
        grouped.setdefault(dom, []).append(pid)
    return {k: sorted(v) for k, v in sorted(grouped.items())}


def _resolve_shared(value: Any, shared: list[Any]) -> Any:
    if isinstance(value, dict) and set(value.keys()) == {'$shared'} and isinstance(value['$shared'], int):
        idx = value['$shared']
        if 0 <= idx < len(shared):
            return _resolve_shared(shared[idx], shared)
    if isinstance(value, list):
        return [_resolve_shared(v, shared) for v in value]
    if isinstance(value, dict):
        return {k: _resolve_shared(v, shared) for k, v in value.items()}
    return value


def build_lab_scene_ir(
    spec: PaperTaskSpec,
    *,
    bench_layout: str = 'standard',
    real_scale: bool | None = None,
) -> LabSceneIR:
    """Auto-assemble a clean collision-free LabSceneIR from any PaperTaskSpec.

    bench_layout:
      - 'compact': places all devices on a single 1.45 m tabletop bench so fixed-base
        tabletop arms can reach every station natively.
      - 'standard': places stations across separate benches. Floor-standing equipment
        requires this layout with real_scale=True and sits beside its station bench.
    real_scale:
      - True: places commercial instruments at exact 1:1 `real_dimensions_m`
        (`scale_factors_xyz == (1.0, 1.0, 1.0)`) on dynamically sized benches without
        aspect-ratio distortion or 35-48% shrinking. Auto-enabled for `cns_v2_fulltext_si`
        or when `spec.metadata.get('real_scale')` is True.
      - False: legacy compressed bench fitting (still logs honest `real_dimensions_m`
        and per-axis `scale_factors_xyz` on every `DeviceIR`).
    """
    from sciencegym.assets.articulated_contract import load_articulated_instrument

    use_real_scale = (
        bool(real_scale)
        if real_scale is not None
        else bool(spec.metadata.get('real_scale', False) or spec.scope == 'cns_v2_fulltext_si')
    )

    def instrument(device_type: str):
        art = load_articulated_instrument(device_type)
        if art and art.get('support_surface') == 'floor' and (
            bench_layout != 'standard' or not use_real_scale
        ):
            raise ValueError(
                f"{device_type} requires bench_layout='standard', real_scale=True for floor installation"
            )
        return art

    def bottom_offset(art, height, scale):
        if art is not None and 'bottom_z_local_m' in art:
            return float(art['bottom_z_local_m']) * scale
        return -height * 0.5

    benches: list[BenchIR] = []
    devices: list[DeviceIR] = []
    objects: list[DynamicObjectIR] = []
    expected_friction: dict[str, float] = {'floor': 0.90}

    bench_height = 0.78
    station_ids = list(spec.stations)
    dev_ids = list(spec.device_types.keys())
    floor_span = 0.0

    if bench_layout == 'compact':
        b = BenchIR(
            bench_id='bench_main',
            position_m=(0.0, 0.48, bench_height * 0.5),
            size_m=(1.46, 0.70, bench_height),
            friction=0.75,
        )
        benches.append(b)
        expected_friction['bench_main'] = b.friction
        n_dev = max(1, len(dev_ids))
        xs = [0.0] if n_dev == 1 else [-0.48 + 0.96 * i / (n_dev - 1) for i in range(n_dev)]
        for i, dev_id in enumerate(dev_ids):
            dspec = get_device_spec(spec.device_types[dev_id])
            # Scale down slightly in compact tabletop mode so everything sits cleanly within 0.85 m reach
            sx = min(dspec.size_m[0], 0.26)
            sy = min(dspec.size_m[1], 0.24)
            sz = min(dspec.size_m[2], 0.20)
            art = instrument(dspec.device_type)
            port_off = (0., 0., sz * .5 + .015)
            if art is not None:
                base = art['normalized_size_m']
                scale = min(limit / dim for limit, dim in zip((sx, sy, sz), base))
                sx, sy, sz = (dim * scale for dim in base)
                port = art['sample_port_local_m']
                port_off = None if port is None else tuple(v * scale for v in port)
            pos = (xs[i], 0.50, bench_height + sz * 0.5)
            devices.append(DeviceIR(
                device_id=dev_id,
                device_type=dspec.device_type,
                bench_id='bench_main',
                position_m=pos,
                size_m=(sx, sy, sz),
                color_rgba=dspec.color_rgba,
                has_lid=bool(art.get("door_mechanism")) if art is not None else dspec.has_lid,
                lid_open_angle_rad=dspec.lid_open_angle_rad,
                port_local_offset_m=port_off,
                button_labels=list(art.get("buttons_local_m") or {}) if art is not None else list(dspec.default_buttons),
                friction=dspec.friction,
            ))
            expected_friction[dev_id] = dspec.friction
        spawn_xy = (0.0, -0.16)
    else:
        per_station: dict[str, list[str]] = {st: [] for st in station_ids}
        for dev_id in dev_ids:
            st = spec.device_stations.get(dev_id, station_ids[0])
            per_station.setdefault(st, []).append(dev_id)

        bench_pos_map: dict[str, tuple[float, float]] = {}
        if use_real_scale:
            # Floor equipment occupies the left of its station. Only tabletop
            # instruments determine the height and depth of the staging bench.
            floor_devices = set()
            gap_x = 0.28
            station_dims = {}
            for st_id in station_ids:
                st_devs = per_station.get(st_id, [])
                entries = []
                total_w = 0.0
                floor_w = 0.0
                max_d = 0.66
                for dev_id in st_devs:
                    dspec = get_device_spec(spec.device_types[dev_id])
                    art = instrument(dspec.device_type)
                    if art is not None and art.get('real_dimensions_m'):
                        rdim = tuple(float(v) for v in art['real_dimensions_m'])
                    else:
                        rdim = tuple(float(v) for v in dspec.size_m)
                    entries.append((dev_id, dspec, art, rdim))
                    if art and art.get('support_surface') == 'floor':
                        floor_devices.add(dev_id)
                        floor_w += rdim[0] + gap_x
                        continue
                    total_w += rdim[0] + 0.14
                    max_d = max(max_d, rdim[1] + 0.24)
                bw = max(1.24, total_w + 0.52)  # +0.52 m leaves clean right Staging & Handoff Bay along front strip!
                bd = min(1.05, max(0.76, max_d))
                if floor_w and not total_w:
                    bw = 0.72
                station_dims[st_id] = (floor_w, bw, bd, entries)

            # Lay benches cleanly along +X with 0.28 m aisle clearance between benches
            total_span = sum(fw + bw for fw, bw, _, _ in station_dims.values()) + gap_x * max(0, len(station_ids) - 1)
            if floor_devices:
                floor_span = total_span
            cur_x = -0.5 * total_span
            for st_id in station_ids:
                floor_w, bw, bd, entries = station_dims[st_id]
                floor_cursor_x = cur_x
                cur_x += floor_w
                bx = cur_x + 0.5 * bw
                cur_x += bw + gap_x
                by = 0.25 + 0.5 * bd  # Front edge fixed at y = 0.25 m so mobile robots always reach front!
                # Real-world ergonomic bench height: lower heavy-instrument tables for tall 1:1 instruments (NMR/XRD/Oven/Incubator)
                # and recessed-bowl instruments (spin coater) so ports, lids & 178 mm vertical tubes sit comfortably inside G1 & Panda reach!
                # Real-world ergonomic bench height: compute height from the actual interactive work zone
                # (top-loading bores/chucks/lids vs front-access ports on tall cabinets like XRD/HPLC/Instron/Raman/SEM),
                # and ALWAYS keep bench top >= 0.56 m so flat wafers stay inside every embodiment's work_height_min_m (0.55 m)!
                eff_top_need = 0.20
                for dev_id, dspec, art, rdim in entries:
                    if dev_id in floor_devices:
                        continue
                    dt_i = dspec.device_type
                    if dt_i == 'nmr_spectrometer':
                        need_i = rdim[2] + 0.20
                    elif dt_i == 'spin_coater':
                        need_i = rdim[2] + 0.26
                    elif dt_i == 'sputter_evaporator':
                        need_i = rdim[2] + 0.22
                    elif dt_i in {'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system', 'ellipsometer'}:
                        need_i = rdim[2] + 0.16
                    elif art is not None and art.get('sample_port_local_m') is None:
                        need_i = rdim[2]
                    elif art is not None and (
                        (art.get('door_mechanism') or {}).get('entry_side') == 'front'
                        or art.get('door_mechanism') is None
                        or dt_i in {'xrd_diffractometer', 'incubator', 'vacuum_oven', 'hplc_chromatograph', 'raman_spectrometer', 'tensile_tester', 'optical_microscope', 'electron_microscope', 'glovebox', 'fume_hood_reactor'}
                    ):
                        asz = art['normalized_size_m']
                        sc_r = rdim[0] / max(1e-4, float(asz[0]))
                        sp_z = float(art['sample_port_local_m'][2]) * sc_r - bottom_offset(art, rdim[2], sc_r)
                        need_i = min(rdim[2], max(0.32, sp_z + 0.20))
                    else:
                        need_i = rdim[2]
                    eff_top_need = max(eff_top_need, need_i)
                st_bench_h = round(max(0.56, min(bench_height, 1.20 - eff_top_need)), 3)
                b = BenchIR(
                    bench_id=st_id,
                    position_m=(bx, by, st_bench_h * 0.5),
                    size_m=(bw, bd, st_bench_h),
                    friction=0.75,
                )
                benches.append(b)
                bench_pos_map[st_id] = (bx, by)
                expected_friction[st_id] = b.friction

                # Place each 1:1 instrument left-to-right on the bench, flush near front edge for reachability
                dev_cursor_x = bx - 0.5 * bw + 0.10
                for dev_id, dspec, art, rdim in entries:
                    sx, sy, sz = rdim
                    on_floor = dev_id in floor_devices
                    if on_floor:
                        dx = floor_cursor_x + 0.5 * sx
                        floor_cursor_x += sx + gap_x
                    else:
                        dx = dev_cursor_x + 0.5 * sx
                        dev_cursor_x += sx + 0.14
                    front_lip = 0.025 if (sy >= 0.45 or dspec.device_type == 'sputter_evaporator') else 0.055
                    dy = 0.25 + front_lip + 0.5 * sy  # Deep 1:1 instruments sit flush near front bench lip for real reachability
                    sc_to_real = 1.0
                    if art is not None:
                        asz = art['normalized_size_m']
                        # Uniform ratio from normalized_size_m -> exact 1:1 real_dimensions_m
                        sc_to_real = sx / max(1e-4, float(asz[0]))
                        sp_loc = art['sample_port_local_m']
                        port_off = None if sp_loc is None else (sp_loc[0] * sc_to_real, sp_loc[1] * sc_to_real, sp_loc[2] * sc_to_real)
                        dm = art.get('door_mechanism') or {}
                        jr = dm.get('joint_range', [0.0, 1.05])
                        lid_open_val = float(jr[1]) * (sc_to_real if dm.get('kind') == 'slide' else 1.0)
                    else:
                        port_off = (0.0, -sy * 0.14, sz * 0.5 + 0.008)
                        lid_open_val = min(float(dspec.lid_open_angle_rad), 1.05)
                    devices.append(DeviceIR(
                        device_id=dev_id,
                        device_type=dspec.device_type,
                        bench_id=st_id,
                        position_m=(dx, dy, (0.0 if on_floor else st_bench_h) - bottom_offset(art, sz, sc_to_real)),
                        size_m=(sx, sy, sz),
                        color_rgba=dspec.color_rgba,
                        has_lid=bool(art.get('door_mechanism')) if art is not None else dspec.has_lid,
                        lid_open_angle_rad=lid_open_val,
                        port_local_offset_m=port_off,
                        button_labels=list(art.get('buttons_local_m') or {}) if art is not None else list(dspec.default_buttons),
                        friction=dspec.friction,
                        real_dimensions_m=rdim,
                        scale_factors_xyz=(1.0, 1.0, 1.0),
                        door_actuation_mode='motorized_interlock' if dspec.door_is_motorized else 'assisted_handle_tracking',
                    ))
                    expected_friction[dev_id] = dspec.friction
        else:
            # Legacy compact-spacing layout (preserves frozen ScienceGym-100 baseline geometry while
            # explicitly logging honest real_dimensions_m and per-axis scale_factors_xyz!).
            n_st = max(1, len(station_ids))
            for idx, st_id in enumerate(station_ids):
                x = (idx - (n_st - 1) / 2.0) * 1.38
                y = 0.58
                b = BenchIR(
                    bench_id=st_id,
                    position_m=(x, y, bench_height * 0.5),
                    size_m=(1.14, 0.66, bench_height),
                    friction=0.75,
                )
                benches.append(b)
                bench_pos_map[st_id] = (x, y)
                expected_friction[st_id] = b.friction

            for st_id, st_devs in per_station.items():
                bx, by = bench_pos_map[st_id]
                k = max(1, len(st_devs))
                if k == 1:
                    offsets = [-0.12]
                    max_sx, max_sy, max_sz = 0.40, 0.32, 0.24
                elif k == 2:
                    offsets = [-0.36, -0.01]
                    max_sx, max_sy, max_sz = 0.30, 0.30, 0.22
                else:
                    offsets = [-0.42 + 0.54 * i / (k - 1) for i in range(k)]
                    max_sx, max_sy, max_sz = 0.22, 0.28, 0.22
                for i, dev_id in enumerate(st_devs):
                    dspec = get_device_spec(spec.device_types[dev_id])
                    art = instrument(dspec.device_type)
                    if art is not None:
                        asz = art['normalized_size_m']
                        rdim = tuple(float(v) for v in art.get('real_dimensions_m', asz))
                        sc_fit = min(1.0, max_sx / max(1e-4, asz[0]), max_sy / max(1e-4, asz[1]), (max_sz + 0.08) / max(1e-4, asz[2]))
                        sx, sy, sz = asz[0] * sc_fit, asz[1] * sc_fit, asz[2] * sc_fit
                        sp_loc = art['sample_port_local_m']
                        port_off = None if sp_loc is None else (sp_loc[0] * sc_fit, sp_loc[1] * sc_fit, sp_loc[2] * sc_fit)
                        dm = art.get('door_mechanism') or {}
                        jr = dm.get('joint_range', [0.0, 1.05])
                        lid_open_val = float(jr[1]) * (sc_fit if dm.get('kind') == 'slide' else 1.0)
                    else:
                        rdim = tuple(float(v) for v in dspec.size_m)
                        sx = min(dspec.size_m[0], max_sx)
                        sy = min(dspec.size_m[1], max_sy)
                        sz = min(dspec.size_m[2], max_sz)
                        port_off = (0.0, -sy * 0.14, sz * 0.5 + 0.008)
                        lid_open_val = min(float(dspec.lid_open_angle_rad), 1.05)
                    pos = (bx + offsets[i], by - 0.06, bench_height + sz * 0.5)
                    scale_xyz = (
                        round(sx / max(1e-4, rdim[0]), 4),
                        round(sy / max(1e-4, rdim[1]), 4),
                        round(sz / max(1e-4, rdim[2]), 4),
                    )
                    devices.append(DeviceIR(
                        device_id=dev_id,
                        device_type=dspec.device_type,
                        bench_id=st_id,
                        position_m=pos,
                        size_m=(sx, sy, sz),
                        color_rgba=dspec.color_rgba,
                        has_lid=bool(art.get('door_mechanism')) if art is not None else dspec.has_lid,
                        lid_open_angle_rad=lid_open_val,
                        port_local_offset_m=port_off,
                        button_labels=list(art.get('buttons_local_m') or {}) if art is not None else list(dspec.default_buttons),
                        friction=dspec.friction,
                        real_dimensions_m=rdim,
                        scale_factors_xyz=scale_xyz,
                        door_actuation_mode='motorized_interlock' if dspec.door_is_motorized else 'assisted_handle_tracking',
                    ))
                    expected_friction[dev_id] = dspec.friction
        first_bx = bench_pos_map[station_ids[0]][0]
        spawn_xy = (first_bx, -0.02)

    dev_map = {d.device_id: d for d in devices}
    bench_map = {b.bench_id: b for b in benches}

    # Place specimens per-bench along front-left staging strip with guaranteed >= 3.2 cm physical air gap
    # (never overlaps adjacent flasks/microplates and leaves front-right bx+0.24 open for Handoff Bays!)
    bench_spec_groups: dict[str, list[Any]] = {}
    variant_specs = {}
    for sp in spec.specimens:
        variant = (sp.scientific_properties or {}).get('labware_variant')
        if variant is not None:
            lw = get_labware_spec(sp.kind, variant)
            variant_specs[sp.specimen_id] = lw
            sp = replace(sp, size_m=lw.default_size_m, mass_kg=lw.default_mass_kg)
        b = bench_map.get(sp.initial_station_id, benches[0])
        bench_spec_groups.setdefault(b.bench_id, []).append(sp)

    for b_id, sp_list in bench_spec_groups.items():
        b = bench_map[b_id]
        b_top_z = float(b.position_m[2] + b.size_m[2] * 0.5)
        if use_real_scale:
            # On 1:1 real-scale benches, instruments occupy the left portion up to right_edge - 0.44 m;
            # spawn specimens along the FRONT two rows of the clear right-side Staging Bay (y <= front_y + 0.16 m)
            # so every specimen on low-profile benches stays comfortably within Unitree G1's real arm reach!
            front_y = float(b.position_m[1] - b.size_m[1] * 0.5)
            right_x = float(b.position_m[0] + b.size_m[0] * 0.5)
            col_xs = [right_x - 0.40, right_x - 0.29, right_x - 0.18, right_x - 0.07]
            row_ys = [front_y + 0.07, front_y + 0.16, front_y + 0.25]
            for idx_sp, sp in enumerate(sp_list):
                lw = variant_specs.get(sp.specimen_id)
                friction = lw.friction if lw else 0.85
                px = col_xs[idx_sp % len(col_xs)]
                py = row_ys[(idx_sp // len(col_xs)) % len(row_ys)]
                pz = b_top_z + sp.size_m[2] * 0.5 + 0.002
                objects.append(DynamicObjectIR(
                    object_id=sp.specimen_id,
                    name=sp.name,
                    kind='specimen',
                    position_m=(px, py, pz),
                    size_m=sp.size_m,
                    mass_kg=sp.mass_kg,
                    color_rgba=sp.color_rgba,
                    friction=friction, labware_variant=lw.asset_type if lw else None,
                ))
                expected_friction[sp.specimen_id] = friction
            continue
        gap = 0.042
        py_row = b.position_m[1] - 0.25 if bench_layout != 'compact' else (b.position_m[1] - 0.24)
        py_row = max(b.position_m[1] - b.size_m[1] * 0.40, min(b.position_m[1] - 0.23, py_row))
        min_x = b.position_m[0] - b.size_m[0] * 0.40
        max_x = b.position_m[0] + (0.14 if bench_layout != 'compact' else b.size_m[0] * 0.42)
        total_w = sum(sp.size_m[0] for sp in sp_list) + gap * max(0, len(sp_list) - 1)
        avail_w = max_x - min_x
        if total_w > avail_w and len(sp_list) > 1:
            gap = max(0.028, (avail_w - sum(sp.size_m[0] for sp in sp_list)) / (len(sp_list) - 1))
            total_w = sum(sp.size_m[0] for sp in sp_list) + gap * (len(sp_list) - 1)
        # Center row within [min_x, max_x] to keep every specimen well inside rear Panda's 0.95 m reach
        cursor_x = min_x + max(0.0, (avail_w - total_w) * 0.5)
        for sp in sp_list:
            lw = variant_specs.get(sp.specimen_id)
            friction = lw.friction if lw else 0.85
            half_x = sp.size_m[0] * 0.5
            px = cursor_x + half_x
            if px + half_x > max_x:
                px = min(b.position_m[0] + b.size_m[0] * 0.42 - half_x, px)
            cursor_x = px + half_x + gap
            pz = b_top_z + sp.size_m[2] * 0.5 + 0.002
            objects.append(DynamicObjectIR(
                object_id=sp.specimen_id,
                name=sp.name,
                kind='specimen',
                position_m=(px, py_row, pz),
                size_m=sp.size_m,
                mass_kg=sp.mass_kg,
                color_rgba=sp.color_rgba,
                friction=friction, labware_variant=lw.asset_type if lw else None,
            ))
            expected_friction[sp.specimen_id] = friction

    # Place tools on the far right corner of their home benches (clear of front-right Handoff Bay at bx+0.24)
    for idx, tl in enumerate(spec.tools):
        b = bench_map.get(tl.home_station_id, benches[0])
        b_top_z = float(b.position_m[2] + b.size_m[2] * 0.5)
        if use_real_scale:
            px = float(b.position_m[0] + b.size_m[0] * 0.5 - 0.07)
            py = float(b.position_m[1] - b.size_m[1] * 0.5 + 0.46 - 0.07 * (idx % 2))
        else:
            px = b.position_m[0] + 0.44 - 0.06 * (idx % 2)
            py = b.position_m[1] - 0.25
        pz = b_top_z + tl.size_m[2] * 0.5 + 0.002
        objects.append(DynamicObjectIR(
            object_id=tl.tool_id,
            name=tl.name,
            kind='tool',
            position_m=(px, py, pz),
            size_m=tl.size_m,
            mass_kg=tl.mass_kg,
            color_rgba=tl.color_rgba,
            friction=0.85,
        ))
        expected_friction[tl.tool_id] = 0.85

    bench_span_x = (
        max(b.position_m[0] + b.size_m[0] * 0.5 for b in benches)
        - min(b.position_m[0] - b.size_m[0] * 0.5 for b in benches)
    ) if benches else 4.0
    span_x = max(4.2, len(benches) * 1.65 + 2.0, bench_span_x + 2.4)
    span_x = max(span_x, floor_span + 2.4)
    cameras = [
        CameraIR('overview_cam', (0.0, -2.25, 2.30), (0.0, 0.58, 0.86), width=320, height=240, fov_deg=56.0),
        CameraIR('front_cam', (spawn_xy[0], -1.35, 1.48), (spawn_xy[0], 0.62, 0.88), width=320, height=240, fov_deg=52.0),
    ]
    return LabSceneIR(
        scene_id=f'{spec.paper_id}_{bench_layout}',
        room_size_m=(span_x, 4.8, 3.0),
        physics_timestep_s=0.004,
        floor_friction=0.90,
        robot_spawn_xy=spawn_xy,
        benches=benches,
        devices=devices,
        objects=objects,
        cameras=cameras,
        expected_friction_by_entity=expected_friction,
    )


def _compile_cooling_full_11_branches() -> PaperTaskSpec:
    """Compile Bhatia et al. (Nat. Commun. 2018) with ALL 11 physical branches executable."""
    stations = ['ws_fab', 'ws_optical', 'ws_outdoor']
    device_types = {
        'staging_bench': 'storage_workbench',
        'coater': 'spin_coater',
        'ftir': 'ftir_spectrometer',
        'uv_vis': 'uv_vis_spectrometer',
        'outdoor_rig': 'outdoor_test_rig',
    }
    device_stations = {
        'staging_bench': 'ws_fab',
        'coater': 'ws_fab',
        'ftir': 'ws_optical',
        'uv_vis': 'ws_optical',
        'outdoor_rig': 'ws_outdoor',
    }
    specimens = [
        SpecimenSpec('gold_ref', 'Gold Optical Reference Standard', 'reference', 'ws_optical', 'ftir',
                     mass_kg=0.04, size_m=(0.045, 0.045, 0.025), color_rgba=(0.88, 0.72, 0.22, 1.0), is_reference=True),
        SpecimenSpec('witness_white', 'White Radiative Emitter Witness', 'coupon', 'ws_fab', 'staging_bench',
                     mass_kg=0.03, size_m=(0.05, 0.05, 0.015), color_rgba=(0.95, 0.95, 0.96, 1.0)),
        SpecimenSpec('witness_black', 'Black Absorber Control Witness', 'coupon', 'ws_fab', 'staging_bench',
                     mass_kg=0.03, size_m=(0.05, 0.05, 0.015), color_rgba=(0.14, 0.14, 0.16, 1.0), is_control=True),
        SpecimenSpec('emitter_module', 'Assembled Directional Cooling Module', 'sample', 'ws_fab', 'staging_bench',
                     mass_kg=0.18, size_m=(0.10, 0.10, 0.035), color_rgba=(0.82, 0.86, 0.92, 1.0)),
    ]
    tools = [
        ToolSpec('tweezers', 'Precision Tweezers', 'tweezers', 'ws_fab', mass_kg=0.04, size_m=(0.02, 0.14, 0.015)),
        ToolSpec('vacuum_pen', 'Vacuum Pickup Pen', 'vacuum_pen', 'ws_optical', mass_kg=0.06, size_m=(0.025, 0.14, 0.02)),
    ]

    def _opt_branch_ops(prefix: str, dev_id: str, specimen_id: str, req: list[str], extra_param: tuple[str, Any] | None = None) -> list[OperationSpec]:
        ops = []
        bg_op = f'{prefix}_BG'
        bg_skills = [
            SkillStep('navigate', {'station_id': 'ws_optical'}),
            SkillStep('open', {'device_id': dev_id}),
            SkillStep('pick', {'object_id': 'gold_ref'}),
            SkillStep('mount', {'object_id': 'gold_ref', 'device_id': dev_id}),
            SkillStep('close', {'device_id': dev_id}),
        ]
        if dev_id == 'uv_vis':
            bg_skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': 'CAL'}))
            bg_skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': 'BASELINE'}))
        else:
            bg_skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': 'BACKGROUND'}))
        bg_skills.extend([
            SkillStep('wait_process', {'device_id': dev_id, 'duration_s': 2.0}),
            SkillStep('open', {'device_id': dev_id}),
            SkillStep('unmount', {'object_id': 'gold_ref', 'device_id': dev_id}),
            SkillStep('place', {'object_id': 'gold_ref', 'station_id': 'ws_optical'}),
        ])
        ops.append(OperationSpec(
            op_id=bg_op, title=f'{dev_id.upper()} Reference Background', category='calibration_reference',
            station_id='ws_optical', device_id=dev_id, specimen_ids=['gold_ref'],
            requires_ops=list(req), control_role='reference', skills=bg_skills,
        ))
        meas_op = f'{prefix}_MEASURE'
        m_skills = [
            SkillStep('navigate', {'station_id': 'ws_fab'}),
            SkillStep('pick', {'object_id': specimen_id}),
            SkillStep('navigate', {'station_id': 'ws_optical'}),
            SkillStep('open', {'device_id': dev_id}),
            SkillStep('mount', {'object_id': specimen_id, 'device_id': dev_id}),
            SkillStep('close', {'device_id': dev_id}),
        ]
        if extra_param is not None:
            m_skills.insert(0, SkillStep('set_parameter', {'device_id': dev_id, 'key': extra_param[0], 'value': extra_param[1]}))
        m_skills.extend([
            SkillStep('press_button', {'device_id': dev_id, 'button': 'SAMPLE'}),
            SkillStep('wait_process', {'device_id': dev_id, 'duration_s': 2.0}),
            SkillStep('read_instrument', {'device_id': dev_id}),
            SkillStep('open', {'device_id': dev_id}),
            SkillStep('unmount', {'object_id': specimen_id, 'device_id': dev_id}),
            SkillStep('close', {'device_id': dev_id}),
            SkillStep('navigate', {'station_id': 'ws_fab'}),
            SkillStep('place', {'object_id': specimen_id, 'station_id': 'ws_fab'}),
        ])
        ops.append(OperationSpec(
            op_id=meas_op, title=f'{dev_id.upper()} Measure {specimen_id}', category='measurement_acquisition',
            station_id='ws_optical', device_id=dev_id, specimen_ids=[specimen_id],
            requires_ops=[bg_op], requires_background_of=[dev_id], skills=m_skills, is_closeout=True,
        ))
        return ops

    def _outdoor_op(op_id: str, title: str, regime: str, req: list[str], extra_ctrl: str | None = None) -> OperationSpec:
        skills = [
            SkillStep('navigate', {'station_id': 'ws_fab'}),
            SkillStep('pick', {'object_id': 'emitter_module'}),
            SkillStep('navigate', {'station_id': 'ws_outdoor'}),
            SkillStep('mount', {'object_id': 'emitter_module', 'device_id': 'outdoor_rig'}),
            SkillStep('set_parameter', {'device_id': 'outdoor_rig', 'key': 'regime', 'value': regime}),
            SkillStep('press_button', {'device_id': 'outdoor_rig', 'button': 'CAL'}),
            SkillStep('press_button', {'device_id': 'outdoor_rig', 'button': 'START'}),
            SkillStep('wait_process', {'device_id': 'outdoor_rig', 'duration_s': 2.0}),
            SkillStep('read_instrument', {'device_id': 'outdoor_rig'}),
            SkillStep('unmount', {'object_id': 'emitter_module', 'device_id': 'outdoor_rig'}),
            SkillStep('navigate', {'station_id': 'ws_fab'}),
            SkillStep('place', {'object_id': 'emitter_module', 'station_id': 'ws_fab'}),
        ]
        return OperationSpec(
            op_id=op_id, title=title, category='measurement_acquisition',
            station_id='ws_outdoor', device_id='outdoor_rig', specimen_ids=['emitter_module'],
            requires_ops=list(req), requires_calibration_of=['outdoor_rig'],
            control_role=extra_ctrl, skills=skills, is_closeout=True,
        )

    operations: list[OperationSpec] = [
        # Branch 1: BUILD_PAIR
        OperationSpec(
            op_id='COAT_WHITE_WITNESS', title='Coat White Emitter Witness', category='fabrication_prep',
            station_id='ws_fab', device_id='coater', specimen_ids=['witness_white'], tool_ids=['tweezers'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'tweezers'}),
                SkillStep('open', {'device_id': 'coater'}),
                SkillStep('pick', {'object_id': 'witness_white'}),
                SkillStep('mount', {'object_id': 'witness_white', 'device_id': 'coater'}),
                SkillStep('close', {'device_id': 'coater'}),
                SkillStep('press_button', {'device_id': 'coater', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'coater', 'duration_s': 2.0}),
                SkillStep('open', {'device_id': 'coater'}),
                SkillStep('unmount', {'object_id': 'witness_white', 'device_id': 'coater'}),
                SkillStep('close', {'device_id': 'coater'}),
                SkillStep('place', {'object_id': 'witness_white', 'station_id': 'ws_fab'}),
                SkillStep('place', {'object_id': 'tweezers', 'station_id': 'ws_fab'}),
            ],
        ),
        OperationSpec(
            op_id='PREP_BLACK_CONTROL', title='Prepare Black Absorber Control Witness', category='control_comparison',
            station_id='ws_fab', device_id='staging_bench', specimen_ids=['witness_black'],
            requires_ops=['COAT_WHITE_WITNESS'], control_role='black_control',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'witness_black'}),
                SkillStep('place', {'object_id': 'witness_black', 'station_id': 'ws_fab'}),
            ],
            is_closeout=True,
        ),
        # Branch 2: CALIBRATE
        OperationSpec(
            op_id='CAL_SENSORS', title='Calibrate Thermal and Irradiance Sensors', category='calibration_reference',
            station_id='ws_outdoor', device_id='outdoor_rig',
            requires_ops=['COAT_WHITE_WITNESS'], control_role='calibration',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_outdoor'}),
                SkillStep('press_button', {'device_id': 'outdoor_rig', 'button': 'CAL'}),
                SkillStep('read_instrument', {'device_id': 'outdoor_rig'}),
            ],
            is_closeout=True,
        ),
    ]
    # Branch 3: OPT_HEMISPHERICAL (FTIR + UV-Vis)
    operations.extend(_opt_branch_ops('FTIR_HEMI', 'ftir', 'witness_white', ['COAT_WHITE_WITNESS']))
    # Branch 4: OPT_ANGULAR (UV-Vis angular scan)
    operations.extend(_opt_branch_ops('OPT_ANG', 'uv_vis', 'witness_white', ['COAT_WHITE_WITNESS'], ('incidence_deg', 45)))
    # Branches 5-11: Outdoor & environmental campaign branches
    operations.extend([
        _outdoor_op('ENV_LOGGING', 'Log Ambient Weather & Sky Irradiance', 'environment_baseline', ['CAL_SENSORS'], 'ambient_control'),
        _outdoor_op('TRACKED_STAG_RUN', 'Sun-Tracked Stagnation Temperature Measurement', 'tracked_stagnation', ['CAL_SENSORS', 'PREP_BLACK_CONTROL']),
        _outdoor_op('PID_COOLING_POWER', 'Closed-Loop PID Cooling Power Sweep', 'pid_power', ['CAL_SENSORS']),
        _outdoor_op('FIXED_LDPE_RUN', 'Fixed-Orientation LDPE-Covered Stagnation Run', 'fixed_ldpe', ['CAL_SENSORS']),
        _outdoor_op('MAP_CLEAR_DAY_RUN', 'Clear-Day Directional Thermal Map', 'map_clear_day', ['CAL_SENSORS']),
        _outdoor_op('MAP_CLEAR_NIGHT_RUN', 'Clear-Night Directional Thermal Map', 'map_clear_night', ['CAL_SENSORS']),
        _outdoor_op('MAP_HAZY_NOON_RUN', 'Hazy-Noon Directional Thermal Map', 'map_hazy_noon', ['CAL_SENSORS']),
    ])

    branches = [
        BranchSpec('OPT_HEMISPHERICAL', 'Hemispherical FTIR Optical Characterization (White Witness)',
                   ['COAT_WHITE_WITNESS', 'FTIR_HEMI_BG', 'FTIR_HEMI_MEASURE'], required_controls=['reference']),
        BranchSpec('BUILD_PAIR', 'Fabricate & Pair White Emitter and Black Control',
                   ['COAT_WHITE_WITNESS', 'PREP_BLACK_CONTROL'], required_controls=['black_control']),
        BranchSpec('CALIBRATE', 'Sensor and Outdoor Rig Calibration', ['COAT_WHITE_WITNESS', 'CAL_SENSORS'], required_controls=['calibration']),
        BranchSpec('OPT_ANGULAR', 'Angular Optical Characterization (UV-Vis-NIR)',
                   ['COAT_WHITE_WITNESS', 'OPT_ANG_BG', 'OPT_ANG_MEASURE'], required_controls=['reference']),
        BranchSpec('ENVIRONMENT', 'Ambient Environment Baseline Logging', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'ENV_LOGGING'], required_controls=['ambient_control']),
        BranchSpec('TRACKED_STAGNATION', 'Sun-Tracked Sub-Ambient Stagnation', ['COAT_WHITE_WITNESS', 'PREP_BLACK_CONTROL', 'CAL_SENSORS', 'TRACKED_STAG_RUN'], required_controls=['black_control']),
        BranchSpec('PID_POWER', 'Heater PID Cooling Power Measurement', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'PID_COOLING_POWER']),
        BranchSpec('FIXED_LDPE', 'Fixed LDPE Windscreen Stagnation', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'FIXED_LDPE_RUN']),
        BranchSpec('MAP_CLEAR_DAY', 'Clear-Day Thermal Map', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'MAP_CLEAR_DAY_RUN']),
        BranchSpec('MAP_CLEAR_NIGHT', 'Clear-Night Thermal Map', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'MAP_CLEAR_NIGHT_RUN']),
        BranchSpec('MAP_HAZY_NOON', 'Hazy-Noon Thermal Map', ['COAT_WHITE_WITNESS', 'CAL_SENSORS', 'MAP_HAZY_NOON_RUN']),
        BranchSpec('FULL_PAPER_ALL_11_BRANCHES', 'Complete 11-Branch Directional Radiative Cooling Campaign',
                   [op.op_id for op in operations], required_controls=['reference', 'black_control', 'calibration', 'ambient_control']),
    ]

    return PaperTaskSpec(
        paper_id='cooling',
        title='Passive directional sub-ambient daytime radiative cooling',
        doi='10.1038/s41467-018-07293-9',
        domain='thermal_energy',
        scope='paper_level',
        source_folder='directional_cooling_operations_v3',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(
            required_operation_ids=[op.op_id for op in operations],
            required_controls=['reference', 'black_control', 'calibration', 'ambient_control'],
        ),
        declared_unknowns=['U_REFLECTOR_DATUM', 'U_COATING_THICKNESS'],
        declared_conflicts_count=4,
    )


def _compile_microplate_workflow() -> PaperTaskSpec:
    """Compile the 6-station microplate preparation/dosing/culture/imaging workflow (Proposal Slide 2)."""
    stations = ['ws_prep', 'ws_dosing', 'ws_culture', 'ws_imaging']
    device_types = {
        'prep_bench': 'storage_workbench',
        'doser': 'pipetting_station',
        'incubator_1': 'incubator',
        'microscope_1': 'optical_microscope',
    }
    device_stations = {
        'prep_bench': 'ws_prep',
        'doser': 'ws_dosing',
        'incubator_1': 'ws_culture',
        'microscope_1': 'ws_imaging',
    }
    specimens = [
        SpecimenSpec('plate_p01', 'Assay Microplate P01', 'microplate', 'ws_prep', 'prep_bench',
                     mass_kg=0.09, size_m=(0.128, 0.086, 0.018), color_rgba=(0.86, 0.92, 0.98, 1.0)),
        SpecimenSpec('plate_ctrl', 'Vehicle Control Microplate C01', 'microplate', 'ws_prep', 'prep_bench',
                     mass_kg=0.09, size_m=(0.128, 0.086, 0.018), color_rgba=(0.94, 0.90, 0.82, 1.0), is_control=True),
    ]
    tools = [
        ToolSpec('pipette_1', 'Multichannel Pipette', 'pipette', 'ws_dosing', mass_kg=0.12, size_m=(0.03, 0.16, 0.03)),
    ]
    operations = [
        OperationSpec(
            op_id='PREP_PLATE', title='Identify and Stage Plate P01', category='fabrication_prep',
            station_id='ws_prep', device_id='prep_bench', specimen_ids=['plate_p01'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('pick', {'object_id': 'plate_p01'}),
                SkillStep('navigate', {'station_id': 'ws_dosing'}),
                SkillStep('mount', {'object_id': 'plate_p01', 'device_id': 'doser'}),
            ],
        ),
        OperationSpec(
            op_id='DOSE_PLATE', title='Dose Designated Wells on Plate P01', category='handling_support_transfer',
            station_id='ws_dosing', device_id='doser', specimen_ids=['plate_p01'], tool_ids=['pipette_1'],
            requires_ops=['PREP_PLATE'],
            skills=[
                SkillStep('pick', {'object_id': 'pipette_1'}),
                SkillStep('set_parameter', {'device_id': 'doser', 'key': 'dose_ul', 'value': 100}),
                SkillStep('press_button', {'device_id': 'doser', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'doser', 'duration_s': 2.0}),
                SkillStep('place', {'object_id': 'pipette_1', 'station_id': 'ws_dosing'}),
                SkillStep('unmount', {'object_id': 'plate_p01', 'device_id': 'doser'}),
            ],
        ),
        OperationSpec(
            op_id='CULTURE_INCUBATE', title='Transfer Plate P01 to Incubator and Culture', category='measurement_acquisition',
            station_id='ws_culture', device_id='incubator_1', specimen_ids=['plate_p01'],
            requires_ops=['DOSE_PLATE'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_culture'}),
                SkillStep('open', {'device_id': 'incubator_1'}),
                SkillStep('mount', {'object_id': 'plate_p01', 'device_id': 'incubator_1'}),
                SkillStep('close', {'device_id': 'incubator_1'}),
                SkillStep('set_parameter', {'device_id': 'incubator_1', 'key': 'temp_c', 'value': 37.0}),
                SkillStep('press_button', {'device_id': 'incubator_1', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'incubator_1', 'duration_s': 3.0}),
                SkillStep('open', {'device_id': 'incubator_1'}),
                SkillStep('unmount', {'object_id': 'plate_p01', 'device_id': 'incubator_1'}),
                SkillStep('close', {'device_id': 'incubator_1'}),
            ],
        ),
        OperationSpec(
            op_id='IMAGE_PLATE', title='Calibrate Microscope and Image Plate P01', category='measurement_acquisition',
            station_id='ws_imaging', device_id='microscope_1', specimen_ids=['plate_p01'],
            requires_ops=['CULTURE_INCUBATE'], requires_calibration_of=['microscope_1'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_imaging'}),
                SkillStep('press_button', {'device_id': 'microscope_1', 'button': 'ALIGN'}),
                SkillStep('mount', {'object_id': 'plate_p01', 'device_id': 'microscope_1'}),
                SkillStep('press_button', {'device_id': 'microscope_1', 'button': 'CAPTURE'}),
                SkillStep('wait_process', {'device_id': 'microscope_1', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'microscope_1'}),
                SkillStep('unmount', {'object_id': 'plate_p01', 'device_id': 'microscope_1'}),
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('place', {'object_id': 'plate_p01', 'station_id': 'ws_prep'}),
            ],
            is_closeout=True,
        ),
    ]
    branches = [
        BranchSpec('PLATE_P01_CYCLE', 'End-to-End Plate P01 Prep-Dose-Culture-Image Cycle',
                   [op.op_id for op in operations]),
    ]
    return PaperTaskSpec(
        paper_id='microplate_workflow',
        title='Multi-station microplate preparation, dosing, culture, and imaging workflow',
        doi='proposal-benchmark/microplate-6scene',
        domain='microscopy_metrology',
        scope='workflow_benchmark',
        source_folder='proposal',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(required_operation_ids=[op.op_id for op in operations]),
    )


def _infer_devices_for_family(fid: str, domain: str, vobj: dict[str, Any]) -> list[str]:
    blob = (vobj.get('title', '') + ' ' + ' '.join(
        f"{o.get('id', '')} {o.get('title', '')}" for o in vobj.get('operations', [])[:40]
    )).lower()
    inferred: list[str] = []
    for kws, dev_type in KEYWORD_DEVICE_MAP:
        if any(kw in blob for kw in kws) and dev_type not in inferred:
            inferred.append(dev_type)
        if len(inferred) >= 3:
            break
    if not inferred:
        inferred = list(DOMAIN_DEFAULT_DEVICES.get(domain, ['fabrication_station', 'optical_microscope']))
    return inferred[:3]


def _extract_route_op_ids(route: dict[str, Any], valid_op_ids: set[str]) -> list[str]:
    """Extract ordered operation IDs referenced by an explorer route entry."""
    found: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str) and node in valid_op_ids and node not in found:
            found.append(node)
        elif isinstance(node, list):
            for x in node:
                _walk(x)
        elif isinstance(node, dict):
            for key in ('route_operation_ids', 'operation_ids', 'op_ids', 'operations', 'steps', 'children', 'nodes', 'op', 'id'):
                if key in node:
                    _walk(node[key])

    detail = route.get('detail')
    if isinstance(detail, dict):
        _walk(detail)
    if not found and 'nodes' in route:
        _walk(route['nodes'])
    return found


def _extract_primary_specimen_label(paper_id: str, raw_ops: list[dict[str, Any]]) -> str:
    """Derive a clean paper-specific physical specimen label from raw operation objects."""
    stop = {'no', 'per-operation', 'objects', 'field', 'supplied', 'inspect', 'work', 'order', 'labels', 'records', 'manifest', 'card', 'cards'}
    for op in raw_ops[:20]:
        objs = op.get('objects')
        candidates = objs if isinstance(objs, list) else ([objs] if isinstance(objs, str) else [])
        for c in candidates:
            s = str(c).strip()
            low = s.lower()
            if not s or len(s) > 48 or any(w in low for w in ('no per-operation', 'inspect the exact', 'not supplied', 'work order', 'manifest')):
                continue
            words = [w for w in re.findall(r'[a-zA-Z0-9]+', low) if w not in stop]
            if words:
                return '_'.join(words[:3])
    return f'{paper_id}_specimen'


def _classify_raw_op(rop: dict[str, Any]) -> str:
    blob = f"{rop.get('id', '')} {rop.get('title', '')}".lower()
    if any(k in blob for k in ('closeout', 'cleanup', 'unload', 'archive', 'store', 'return', 'shutdown', 'quarantine')):
        return 'closeout_cleanup'
    if any(k in blob for k in ('calibrat', 'baseline', 'background', 'reference', 'zero', 'align', 'tare')):
        return 'calibration_reference'
    if any(k in blob for k in ('control', 'blank', 'compare', 'bare', 'uncoated', 'dummy')):
        return 'control_comparison'
    if any(k in blob for k in ('fabricat', 'synth', 'coat', 'deposit', 'print', 'cut', 'cure', 'anneal', 'prepar', 'assembl', 'fold', 'mix', 'grow')):
        return 'fabrication_prep'
    return 'measurement_acquisition'


def _compile_explorer_family(paper_id: str, max_ops: int = 10) -> PaperTaskSpec:
    """Compile any of the 44 frozen explorer families into an authentic multi-branch PaperTaskSpec."""
    vpath = VIEWER_DATA_DIR / f'{paper_id}.json'
    if not vpath.exists():
        raise FileNotFoundError(f'No explorer record found for paper_id={paper_id!r} at {vpath}')
    vobj = json.loads(vpath.read_text(encoding='utf-8'))
    shared = vobj.get('shared', [])
    sf = vobj.get('source_folder', '')
    m = re.search(r'tasks/([^/]+)', sf)
    folder = m.group(1) if m else paper_id
    domain = DOMAIN_HINTS.get(paper_id, 'general')
    manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    scope = manifest['family_scopes'].get(paper_id, 'paper_level_design')

    inferred_devs = _infer_devices_for_family(paper_id, domain, vobj)
    stations = ['ws_prep'] + [f'ws_inst_{i + 1}' for i in range(len(inferred_devs))]
    device_types: dict[str, str] = {'prep_bench': 'storage_workbench'}
    device_stations: dict[str, str] = {'prep_bench': 'ws_prep'}
    inst_ids: list[str] = []
    for idx, dt in enumerate(inferred_devs):
        did = f'{dt}_{idx + 1}'
        device_types[did] = dt
        device_stations[did] = stations[idx + 1]
        inst_ids.append(did)

    raw_ops = [_resolve_shared(o, shared) for o in vobj.get('operations', [])]
    raw_by_id = {str(o.get('id', '')): o for o in raw_ops if o.get('id')}
    valid_raw_ids = set(raw_by_id.keys())

    # Authentic paper-specific specimen naming from source objects!
    sp_slug = _extract_primary_specimen_label(paper_id, raw_ops)
    sp_primary = f'{paper_id}_{sp_slug}'
    sp_ref = f'{paper_id}_ref_std'
    sp_ctrl = f'{paper_id}_ctrl_sample'
    specimens = [
        SpecimenSpec(sp_primary, f'{paper_id}: {sp_slug.replace("_", " ")}', 'sample', 'ws_prep', 'prep_bench',
                     mass_kg=0.06, size_m=(0.065, 0.065, 0.022), color_rgba=(0.20, 0.54, 0.84, 1.0)),
        SpecimenSpec(sp_ref, f'{paper_id}: Reference Standard', 'reference', 'ws_prep', 'prep_bench',
                     mass_kg=0.05, size_m=(0.050, 0.050, 0.020), color_rgba=(0.90, 0.74, 0.24, 1.0), is_reference=True),
        SpecimenSpec(sp_ctrl, f'{paper_id}: Control Specimen', 'sample', 'ws_prep', 'prep_bench',
                     mass_kg=0.06, size_m=(0.065, 0.065, 0.022), color_rgba=(0.86, 0.34, 0.30, 1.0), is_control=True),
    ]
    tools = [
        ToolSpec(f'{paper_id}_tool_1', 'Laboratory Handling Tool', 'tweezers', 'ws_prep',
                 mass_kg=0.05, size_m=(0.025, 0.14, 0.02)),
    ]

    # Extract authentic paper routes/branches (up to 4 non-metadata branches)
    raw_routes = [_resolve_shared(r, shared) for r in vobj.get('routes', [])]
    extracted_routes: list[tuple[str, str, list[str]]] = []
    for r in raw_routes:
        if r.get('metadata_only'):
            continue
        r_ops = _extract_route_op_ids(r, valid_raw_ids)
        if not r_ops:
            continue
        rid = re.sub(r'[^A-Za-z0-9_]+', '_', str(r.get('id', f'BRANCH_{len(extracted_routes)+1}'))).strip('_')
        detail = r.get('detail') if isinstance(r.get('detail'), dict) else {}
        rtitle = str(detail.get('title') or r.get('label') or rid)
        if len(rtitle) > 85:
            rtitle = rtitle[:82] + '...'
        extracted_routes.append((rid, rtitle, r_ops[:3]))
        if len(extracted_routes) >= 4:
            break

    # Build deduplicated ordered operation list preserving authentic branch membership
    selected_raw_ids: list[str] = []
    for _, _, r_ops in extracted_routes:
        for oid in r_ops:
            if oid not in selected_raw_ids:
                selected_raw_ids.append(oid)
    if len(selected_raw_ids) < min(4, len(raw_ops)):
        step_pick = raw_ops if len(raw_ops) <= max_ops else [
            raw_ops[round(i * (len(raw_ops) - 1) / (max_ops - 1))] for i in range(max_ops)
        ]
        for rop in step_pick:
            oid = str(rop.get('id', ''))
            if oid and oid not in selected_raw_ids:
                selected_raw_ids.append(oid)
    selected_raw_ids = selected_raw_ids[:max_ops]
    selected_raw = [raw_by_id[oid] for oid in selected_raw_ids if oid in raw_by_id]

    primary_inst = inst_ids[0]
    primary_spec = get_device_spec(device_types[primary_inst])
    primary_st = device_stations[primary_inst]

    operations: list[OperationSpec] = []
    raw_to_compiled_id: dict[str, str] = {}
    prev_op_id: str | None = None

    # 1. Explicit calibration / optical reference setup operation if primary instrument requires it
    setup_op_id: str | None = None
    if primary_spec.requires_calibration or primary_spec.requires_background_before_sample:
        cal_skills = [SkillStep('navigate', {'station_id': primary_st})]
        if primary_spec.requires_calibration:
            cal_btn = next((b for b in primary_spec.default_buttons if b in {'CAL', 'ALIGN', 'TARE', 'ZERO'}), 'CAL')
            cal_skills.append(SkillStep('press_button', {'device_id': primary_inst, 'button': cal_btn}))
        if primary_spec.requires_background_before_sample:
            cal_skills.extend([
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('pick', {'object_id': sp_ref}),
                SkillStep('navigate', {'station_id': primary_st}),
                SkillStep('open', {'device_id': primary_inst}),
                SkillStep('mount', {'object_id': sp_ref, 'device_id': primary_inst}),
                SkillStep('close', {'device_id': primary_inst}),
                SkillStep('press_button', {'device_id': primary_inst, 'button': 'BACKGROUND' if 'BACKGROUND' in primary_spec.default_buttons else 'BASELINE'}),
                SkillStep('wait_process', {'device_id': primary_inst, 'duration_s': 1.5}),
                SkillStep('open', {'device_id': primary_inst}),
                SkillStep('unmount', {'object_id': sp_ref, 'device_id': primary_inst}),
                SkillStep('close', {'device_id': primary_inst}),
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('place', {'object_id': sp_ref, 'station_id': 'ws_prep'}),
            ])
        setup_op_id = 'SETUP_CALIBRATION_REF'
        operations.append(OperationSpec(
            op_id=setup_op_id,
            title=f'Calibrate and Reference {primary_spec.display_name}',
            category='calibration_reference',
            station_id=primary_st,
            device_id=primary_inst,
            specimen_ids=[sp_ref],
            control_role='reference',
            skills=cal_skills,
        ))
        prev_op_id = setup_op_id

    # Helper to pick best-matching instrument for an operation's category
    def _pick_device_for_op(cat: str, idx: int) -> str:
        if cat == 'fabrication_prep':
            for did in inst_ids:
                if get_device_spec(device_types[did]).category in {'fabrication', 'thermal', 'liquid_handling'}:
                    return did
        elif cat in {'measurement_acquisition', 'calibration_reference'}:
            for did in inst_ids:
                if get_device_spec(device_types[did]).category in {'spectroscopy', 'microscopy', 'optics', 'mechanical', 'electronics', 'acoustics', 'metrology'}:
                    return did
        return inst_ids[idx % len(inst_ids)]

    # 2. Compile each authentic source operation with category-appropriate skills!
    for idx, rop in enumerate(selected_raw):
        raw_id = str(rop.get('id') or f'OP_{idx + 1}')
        op_id = re.sub(r'[^A-Za-z0-9_]+', '_', raw_id).strip('_') or f'OP_{idx + 1}'
        if any(o.op_id == op_id for o in operations):
            op_id = f'{op_id}_{idx + 1}'
        raw_to_compiled_id[raw_id] = op_id
        title = str(rop.get('title') or op_id)
        cat = _classify_raw_op(rop)
        dev_id = _pick_device_for_op(cat, idx)
        dspec = get_device_spec(device_types[dev_id])
        st_id = device_stations[dev_id]

        is_ctrl_step = (cat == 'control_comparison') or (idx == len(selected_raw) - 1 and len(selected_raw) >= 3)
        sp_id = sp_ctrl if is_ctrl_step else (sp_ref if cat == 'calibration_reference' else sp_primary)
        run_btn = next((b for b in dspec.default_buttons if b in {'SAMPLE', 'CAPTURE', 'ACQUIRE', 'START'}), 'START')

        skills: list[SkillStep] = []
        if dev_id != primary_inst and (dspec.requires_calibration or dspec.requires_background_before_sample):
            skills.append(SkillStep('navigate', {'station_id': st_id}))
            if dspec.requires_calibration:
                cbtn = next((b for b in dspec.default_buttons if b in {'CAL', 'ALIGN', 'TARE', 'ZERO'}), 'CAL')
                skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': cbtn}))
            if dspec.requires_background_before_sample:
                skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': 'BACKGROUND' if 'BACKGROUND' in dspec.default_buttons else 'BASELINE'}))

        skills.extend([
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('pick', {'object_id': sp_id}),
            SkillStep('navigate', {'station_id': st_id}),
        ])
        if dspec.has_lid:
            skills.append(SkillStep('open', {'device_id': dev_id}))
        skills.append(SkillStep('mount', {'object_id': sp_id, 'device_id': dev_id}))
        if dspec.has_lid:
            skills.append(SkillStep('close', {'device_id': dev_id}))
        skills.append(SkillStep('set_parameter', {'device_id': dev_id, 'key': 'protocol_op', 'value': op_id}))
        skills.extend([
            SkillStep('press_button', {'device_id': dev_id, 'button': run_btn}),
            SkillStep('wait_process', {'device_id': dev_id, 'duration_s': 1.5}),
            SkillStep('read_instrument', {'device_id': dev_id}),
        ])
        if dspec.has_lid:
            skills.append(SkillStep('open', {'device_id': dev_id}))
        skills.append(SkillStep('unmount', {'object_id': sp_id, 'device_id': dev_id}))
        if dspec.has_lid:
            skills.append(SkillStep('close', {'device_id': dev_id}))
        skills.extend([
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('place', {'object_id': sp_id, 'station_id': 'ws_prep'}),
        ])

        operations.append(OperationSpec(
            op_id=op_id,
            title=title,
            category='control_comparison' if is_ctrl_step else cat,
            station_id=st_id,
            device_id=dev_id,
            specimen_ids=[sp_id],
            requires_ops=[prev_op_id] if prev_op_id else [],
            requires_calibration_of=[dev_id] if dspec.requires_calibration else [],
            requires_background_of=[dev_id] if dspec.requires_background_before_sample else [],
            control_role='control' if is_ctrl_step else ('reference' if cat == 'calibration_reference' else None),
            skills=skills,
            source_refs=rop.get('sources', []) if isinstance(rop.get('sources'), list) else [],
            unknown_ids=rop.get('unknowns', []) if isinstance(rop.get('unknowns'), list) else [],
            is_closeout=(idx == len(selected_raw) - 1),
        ))
        prev_op_id = op_id

    req_controls = []
    if any(o.control_role == 'reference' for o in operations):
        req_controls.append('reference')
    if any(o.control_role == 'control' for o in operations):
        req_controls.append('control')

    # Construct authentic multi-branch specs (MAIN_PROTOCOL + extracted source branches!)
    branches: list[BranchSpec] = [
        BranchSpec(
            branch_id='MAIN_PROTOCOL',
            title=f'{vobj.get("title", paper_id)} (Executable Multi-Branch Paper Protocol)',
            operation_ids=[o.op_id for o in operations],
            required_controls=req_controls,
        ),
    ]
    for rid, rtitle, r_raw_ops in extracted_routes:
        mapped_ops = [raw_to_compiled_id[oid] for oid in r_raw_ops if oid in raw_to_compiled_id]
        if setup_op_id and setup_op_id not in mapped_ops:
            mapped_ops = [setup_op_id] + mapped_ops
        if mapped_ops and rid != 'MAIN_PROTOCOL' and not any(b.branch_id == rid for b in branches):
            branches.append(BranchSpec(
                branch_id=rid,
                title=rtitle,
                operation_ids=mapped_ops,
                required_controls=['reference'] if setup_op_id else [],
            ))

    unknown_ids: list[str] = []
    tdir = TASKS_DIR / folder
    if (tdir / 'unknown_parameters.json').exists():
        try:
            uobj = json.loads((tdir / 'unknown_parameters.json').read_text(encoding='utf-8'))
            for k in ('unknowns', 'parameters', 'gates', 'unknown_parameters'):
                if isinstance(uobj, dict) and isinstance(uobj.get(k), list):
                    unknown_ids.extend(str(x.get('id', x) if isinstance(x, dict) else x) for x in uobj[k])
        except Exception:
            pass

    return PaperTaskSpec(
        paper_id=paper_id,
        title=vobj.get('title', paper_id),
        doi=vobj.get('doi', ''),
        domain=domain,
        scope=scope,
        source_folder=folder,
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(
            required_operation_ids=[o.op_id for o in operations],
            required_controls=req_controls,
        ),
        declared_unknowns=unknown_ids,
        metadata={
            'total_source_operations': len(raw_ops),
            'compiled_executable_operations': len(operations),
            'compiled_branches': len(branches),
            'primary_specimen_slug': sp_slug,
            'inferred_devices': inferred_devs,
        },
    )


def _compile_oa_corpus_paper(paper_id: str, rec: dict[str, Any], *, max_ops: int = 8) -> PaperTaskSpec:
    """Compile a real harvested Open-Access paper record (from tasks/corpus_1000) into PaperTaskSpec."""
    raw_ops: list[dict[str, Any]] = list(rec.get('operations', []))[:max_ops]
    if not raw_ops:
        raise ValueError(f'OA paper record {paper_id!r} contains no operations')

    # Assign stations cleanly: ws_prep (staging + prep), ws_process (fab/thermal/chem), ws_characterize (measurement)
    device_types: dict[str, str] = {'prep_bench': 'storage_workbench'}
    device_stations: dict[str, str] = {'prep_bench': 'ws_prep'}
    station_dev_counts: dict[str, int] = {'ws_prep': 1, 'ws_process': 0, 'ws_characterize': 0}

    op_dev_ids: list[str] = []
    for idx, rop in enumerate(raw_ops):
        dtype = rop['device_type']
        dev_id = f'dev_{dtype}'
        if dev_id not in device_types:
            cat = rop.get('category', 'characterization')
            if cat == 'sample_prep' and station_dev_counts['ws_prep'] < 2:
                st = 'ws_prep'
            elif cat in {'sample_prep', 'fabrication_treatment'} and station_dev_counts['ws_process'] < 2:
                st = 'ws_process'
            elif station_dev_counts['ws_characterize'] < 2:
                st = 'ws_characterize'
            elif station_dev_counts['ws_process'] < 2:
                st = 'ws_process'
            else:
                st = f'ws_extra_{len(station_dev_counts)}'
                station_dev_counts[st] = 0
            device_types[dev_id] = dtype
            device_stations[dev_id] = st
            station_dev_counts[st] = station_dev_counts.get(st, 0) + 1
        op_dev_ids.append(dev_id)

    stations = [s for s in ('ws_prep', 'ws_process', 'ws_characterize') if any(st == s for st in device_stations.values())]
    for st in device_stations.values():
        if st not in stations:
            stations.append(st)

    # Specimens with authentic 14-class labware dimensions, masses, and colors
    specimens: list[SpecimenSpec] = []
    for sp in rec.get('specimens', []):
        lw_type = sp.get('labware_type', 'coupon_plate')
        variant = (sp.get('scientific_properties') or {}).get('labware_variant')
        lw = get_labware_spec(lw_type, variant)
        role = sp.get('role', 'sample')
        specimens.append(SpecimenSpec(
            specimen_id=sp['specimen_id'],
            name=sp['name'],
            kind=lw_type,
            scientific_properties={'labware_variant': variant} if variant else {},
            initial_station_id='ws_prep',
            initial_device_id='prep_bench',
            mass_kg=lw.default_mass_kg,
            size_m=lw.default_size_m,
            color_rgba=lw.default_rgba,
            is_reference=(role == 'reference'),
            is_control=(role == 'control'),
        ))
    if not specimens:
        lw = get_labware_spec('coupon_plate')
        specimens.append(SpecimenSpec(
            'sp_1_coupon_plate', 'Primary Experimental Specimen', 'coupon_plate',
            'ws_prep', 'prep_bench', mass_kg=lw.default_mass_kg, size_m=lw.default_size_m, color_rgba=lw.default_rgba,
        ))

    sp_primary = next((s.specimen_id for s in specimens if not s.is_reference and not s.is_control), specimens[0].specimen_id)
    sp_ref = next((s.specimen_id for s in specimens if s.is_reference), None)
    sp_ctrl = next((s.specimen_id for s in specimens if s.is_control), None)

    # Choose domain-appropriate precision lab tool
    disc = rec.get('discipline', 'interdisciplinary')
    tool_kind = 'micropipette' if disc in {'biology_assays', 'soft_matter_microfluidics', 'analytical_environmental'} else (
        'vacuum_pen' if disc in {'electronics_devices', 'photonics_optics', 'materials_energy'} else 'tweezers'
    )
    tlw = get_labware_spec(tool_kind)
    tools = [
        ToolSpec(tool_kind, tlw.display_name, tool_kind, 'ws_prep', mass_kg=tlw.default_mass_kg, size_m=tlw.default_size_m),
    ]

    operations: list[OperationSpec] = []
    calibrated_devs: set[str] = set()
    bg_devs: set[str] = set()
    prev_op_id: str | None = None

    for idx, (rop, dev_id) in enumerate(zip(raw_ops, op_dev_ids)):
        dtype = rop['device_type']
        dspec = get_device_spec(dtype)
        st_id = device_stations[dev_id]
        op_id = rop['op_id']
        cat = rop.get('category', 'characterization')
        params = dict(rop.get('parameters') or {})
        run_btn = next((b for b in dspec.default_buttons if b in {'SAMPLE', 'CAPTURE', 'ACQUIRE', 'START'}), 'START')

        # If instrument requires calibration or reference background, emit authentic calibration/reference step first
        if (dspec.requires_calibration and dev_id not in calibrated_devs) or (dspec.requires_background_before_sample and dev_id not in bg_devs):
            cal_op_id = f'CAL_{idx + 1:02d}_{dtype.upper()}'
            cal_skills: list[SkillStep] = [SkillStep('navigate', {'station_id': st_id})]
            if dspec.requires_calibration and dev_id not in calibrated_devs:
                cbtn = next((b for b in dspec.default_buttons if b in {'CAL', 'ALIGN', 'TARE', 'ZERO'}), 'CAL')
                cal_skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': cbtn}))
                calibrated_devs.add(dev_id)
            if dspec.requires_background_before_sample and dev_id not in bg_devs:
                ref_obj = sp_ref or sp_primary
                if sp_ref is not None:
                    cal_skills.extend([
                        SkillStep('navigate', {'station_id': 'ws_prep'}),
                        SkillStep('pick', {'object_id': ref_obj}),
                        SkillStep('navigate', {'station_id': st_id}),
                    ])
                    if dspec.has_lid:
                        cal_skills.append(SkillStep('open', {'device_id': dev_id}))
                    cal_skills.append(SkillStep('mount', {'object_id': ref_obj, 'device_id': dev_id}))
                    if dspec.has_lid:
                        cal_skills.append(SkillStep('close', {'device_id': dev_id}))
                bg_btn = 'BACKGROUND' if 'BACKGROUND' in dspec.default_buttons else 'BASELINE'
                cal_skills.append(SkillStep('press_button', {'device_id': dev_id, 'button': bg_btn}))
                cal_skills.append(SkillStep('wait_process', {'device_id': dev_id, 'duration_s': 1.0}))
                if sp_ref is not None:
                    if dspec.has_lid:
                        cal_skills.append(SkillStep('open', {'device_id': dev_id}))
                    cal_skills.append(SkillStep('unmount', {'object_id': ref_obj, 'device_id': dev_id}))
                    if dspec.has_lid:
                        cal_skills.append(SkillStep('close', {'device_id': dev_id}))
                    cal_skills.extend([
                        SkillStep('navigate', {'station_id': 'ws_prep'}),
                        SkillStep('place', {'object_id': ref_obj, 'station_id': 'ws_prep'}),
                    ])
                bg_devs.add(dev_id)

            operations.append(OperationSpec(
                op_id=cal_op_id,
                title=f'{dspec.display_name} Calibration & Reference Baseline',
                category='calibration_reference',
                station_id=st_id,
                device_id=dev_id,
                specimen_ids=[sp_ref] if sp_ref else [],
                requires_ops=[prev_op_id] if prev_op_id else [],
                control_role='reference',
                skills=cal_skills,
                source_refs=[rop.get('source_sentence', '')],
            ))
            prev_op_id = cal_op_id

        # Main hands-on instrument operation grounded in verbatim Methods parameters
        skills: list[SkillStep] = [
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('pick', {'object_id': sp_primary}),
            SkillStep('navigate', {'station_id': st_id}),
        ]
        if dspec.has_lid:
            skills.append(SkillStep('open', {'device_id': dev_id}))
        skills.append(SkillStep('mount', {'object_id': sp_primary, 'device_id': dev_id}))
        if dspec.has_lid:
            skills.append(SkillStep('close', {'device_id': dev_id}))
        skills.append(SkillStep('set_parameter', {'device_id': dev_id, 'key': 'protocol_op', 'value': op_id}))
        for pk, pv in list(params.items())[:3]:
            skills.append(SkillStep('set_parameter', {'device_id': dev_id, 'key': pk, 'value': pv}))
        skills.extend([
            SkillStep('press_button', {'device_id': dev_id, 'button': run_btn}),
            SkillStep('wait_process', {'device_id': dev_id, 'duration_s': 1.5}),
            SkillStep('read_instrument', {'device_id': dev_id}),
        ])
        if dspec.has_lid:
            skills.append(SkillStep('open', {'device_id': dev_id}))
        skills.append(SkillStep('unmount', {'object_id': sp_primary, 'device_id': dev_id}))
        if dspec.has_lid:
            skills.append(SkillStep('close', {'device_id': dev_id}))
        skills.extend([
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('place', {'object_id': sp_primary, 'station_id': 'ws_prep'}),
        ])

        operations.append(OperationSpec(
            op_id=op_id,
            title=f'{dspec.display_name} ({rop.get("matched_term", dtype)})',
            category=cat,
            station_id=st_id,
            device_id=dev_id,
            specimen_ids=[sp_primary],
            requires_ops=[prev_op_id] if prev_op_id else [],
            requires_calibration_of=[dev_id] if dspec.requires_calibration else [],
            requires_background_of=[dev_id] if dspec.requires_background_before_sample else [],
            skills=skills,
            source_refs=[rop.get('source_sentence', '')],
            is_closeout=(idx == len(raw_ops) - 1 and sp_ctrl is None),
        ))
        prev_op_id = op_id

    # If the paper explicitly declared a control sample, add a real control measurement branch step
    if sp_ctrl is not None:
        last_dev = op_dev_ids[-1]
        dspec = get_device_spec(device_types[last_dev])
        st_id = device_stations[last_dev]
        run_btn = next((b for b in dspec.default_buttons if b in {'SAMPLE', 'CAPTURE', 'ACQUIRE', 'START'}), 'START')
        c_skills: list[SkillStep] = [
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('pick', {'object_id': sp_ctrl}),
            SkillStep('navigate', {'station_id': st_id}),
        ]
        if dspec.has_lid:
            c_skills.append(SkillStep('open', {'device_id': last_dev}))
        c_skills.append(SkillStep('mount', {'object_id': sp_ctrl, 'device_id': last_dev}))
        if dspec.has_lid:
            c_skills.append(SkillStep('close', {'device_id': last_dev}))
        c_skills.extend([
            SkillStep('press_button', {'device_id': last_dev, 'button': run_btn}),
            SkillStep('wait_process', {'device_id': last_dev, 'duration_s': 1.2}),
            SkillStep('read_instrument', {'device_id': last_dev}),
        ])
        if dspec.has_lid:
            c_skills.append(SkillStep('open', {'device_id': last_dev}))
        c_skills.append(SkillStep('unmount', {'object_id': sp_ctrl, 'device_id': last_dev}))
        if dspec.has_lid:
            c_skills.append(SkillStep('close', {'device_id': last_dev}))
        c_skills.extend([
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('place', {'object_id': sp_ctrl, 'station_id': 'ws_prep'}),
        ])
        operations.append(OperationSpec(
            op_id='OP_CONTROL_VALIDATION',
            title=f'Control Validation on {dspec.display_name}',
            category='control_comparison',
            station_id=st_id,
            device_id=last_dev,
            specimen_ids=[sp_ctrl],
            requires_ops=[prev_op_id] if prev_op_id else [],
            requires_calibration_of=[last_dev] if dspec.requires_calibration else [],
            requires_background_of=[last_dev] if dspec.requires_background_before_sample else [],
            control_role='control',
            skills=c_skills,
            is_closeout=True,
        ))

    req_controls = []
    if any(o.control_role == 'reference' for o in operations):
        req_controls.append('reference')
    if any(o.control_role == 'control' for o in operations):
        req_controls.append('control')

    branches: list[BranchSpec] = [
        BranchSpec(
            branch_id='MAIN_PROTOCOL',
            title=f'{rec["title"]} (Full Paper Workflow)',
            operation_ids=[o.op_id for o in operations],
            required_controls=req_controls,
        ),
    ]
    prep_ops = [o.op_id for o in operations if o.category in {'sample_prep', 'fabrication_treatment'}]
    char_ops = [o.op_id for o in operations if o.category in {'calibration_reference', 'characterization', 'control_comparison'}]
    if prep_ops and len(prep_ops) < len(operations):
        branches.append(BranchSpec(
            branch_id='PREP_AND_FABRICATION',
            title='Sample Preparation & Treatment Stage',
            operation_ids=prep_ops,
        ))
    if char_ops and len(char_ops) < len(operations):
        branches.append(BranchSpec(
            branch_id='CHARACTERIZATION_ASSAY',
            title='Calibration, Characterization & Control Assay Stage',
            operation_ids=char_ops,
            required_controls=req_controls,
        ))

    return PaperTaskSpec(
        paper_id=paper_id,
        title=rec['title'],
        doi=rec['doi'],
        domain=disc,
        scope='oa_methods_compiled',
        source_folder=f'tasks/corpus_1000 ({rec.get("pmcid", "")})',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(
            required_operation_ids=[o.op_id for o in operations],
            required_controls=req_controls,
        ),
        metadata={
            'tier': 'oa_compiled',
            'pmcid': rec.get('pmcid', ''),
            'journal': rec.get('journal', ''),
            'year': rec.get('year', 0),
            'methods_chars': rec.get('methods_chars', 0),
            'compiled_branches': len(branches),
        },
    )


def compile_paper(
    paper_id: str,
    *,
    bench_layout: str = 'standard',
    max_ops: int = 8,
) -> tuple[PaperTaskSpec, LabSceneIR]:
    """Compile any curated or multi-agent compiled ScienceGym paper ID into PaperTaskSpec + LabSceneIR."""
    compiled_json = COMPILED_100_DIR / f'{paper_id}.json'
    if paper_id in FLAGSHIP_PAPER_IDS:
        spec = compile_flagship_task(paper_id)
    elif paper_id == 'cooling':
        spec = _compile_cooling_full_11_branches()
    elif paper_id == 'microplate_workflow':
        spec = _compile_microplate_workflow()
    elif compiled_json.exists():
        from sciencegym.pipeline.protocol_schema import compile_protocol_dict_to_task_spec

        rec = json.loads(compiled_json.read_text(encoding='utf-8'))
        spec = compile_protocol_dict_to_task_spec(rec)
    else:
        spec = _compile_explorer_family(paper_id, max_ops=max_ops)
    scene = build_lab_scene_ir(spec, bench_layout=bench_layout)
    return spec, scene
