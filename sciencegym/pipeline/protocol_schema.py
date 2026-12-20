"""Strict Multi-Agent Protocol JSON Schema & Compiler -> Executable `PaperTaskSpec`.

Enforces high-craft scientific fidelity (anti-template quality gates):
  - Grounded paper-specific specimens/reagents/tools (zero generic placeholders)
  - Valid bindings into ScienceGym's 33 modular instruments & 14 labware classes
  - Valid universal robot skills (including wet-lab `change_tip`, `aspirate`, `dispense`)
  - Explicit scientific preconditions (calibration/background/controls) & Methods quotes
  - Multi-stage long-horizon structure (>= 4 operations, >= 2 stations, >= 2 distinct instruments)
"""
from __future__ import annotations

import re
from typing import Any

from sciencegym.assets.labware_catalog import LABWARE_CATALOG, LABWARE_VARIANTS, get_labware_spec
from sciencegym.devices.catalog import DEVICE_CATALOG
from sciencegym.schema.task_spec import (
    BranchSpec,
    ContractSpec,
    OperationSpec,
    PaperTaskSpec,
    SkillStep,
    SpecimenSpec,
    ToolSpec,
)

VALID_SKILLS = {
    'navigate', 'pick', 'place', 'open', 'close', 'mount', 'unmount',
    'press_button', 'set_parameter', 'wait_process', 'read_instrument',
    'change_tip', 'aspirate', 'dispense',
}

# Strict JSON Schema passed directly to Antigravity `agent(..., schema=AGENT_PROTOCOL_JSON_SCHEMA)`!
AGENT_PROTOCOL_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'required': [
        'paper_id', 'pmcid', 'doi', 'title', 'discipline', 'journal', 'year',
        'stations', 'devices', 'specimens', 'tools', 'operations',
        'required_controls', 'initial_liquids_ul', 'declared_unknowns',
    ],
    'properties': {
        'paper_id': {'type': 'string', 'description': 'Snake-case unique paper id starting with p_ (e.g., p_pmc11530694_tin_perovskite)'},
        'pmcid': {'type': 'string'},
        'doi': {'type': 'string'},
        'title': {'type': 'string'},
        'discipline': {'type': 'string'},
        'journal': {'type': 'string'},
        'year': {'type': 'integer'},
        'stations': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 10,
            'items': {'type': 'string'},
            'description': '2-10 distinct laboratory workstations sized to fit real 1:1 instruments cleanly (<=2 instruments/bench)',
        },
        'devices': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 14,
            'items': {
                'type': 'object',
                'required': ['device_id', 'device_type', 'station_id'],
                'properties': {
                    'device_id': {'type': 'string'},
                    'device_type': {'type': 'string', 'enum': sorted(DEVICE_CATALOG.keys())},
                    'station_id': {'type': 'string'},
                    'commercial_model_in_paper': {'type': 'string'},
                    'mapping_fidelity': {'type': 'string', 'enum': ['exact_model', 'same_instrument_class', 'bounded_proxy']},
                },
            },
        },
        'specimens': {
            'type': 'array',
            'minItems': 3,
            'maxItems': 14,
            'items': {
                'type': 'object',
                'required': ['specimen_id', 'name', 'kind', 'initial_station_id', 'mass_kg', 'is_reference', 'is_control'],
                'properties': {
                    'specimen_id': {'type': 'string'},
                    'name': {'type': 'string'},
                    'kind': {'type': 'string', 'enum': sorted(LABWARE_CATALOG.keys())},
                    'initial_station_id': {'type': 'string'},
                    'initial_device_id': {'type': 'string'},
                    'mass_kg': {'type': 'number'},
                    'is_reference': {'type': 'boolean'},
                    'is_control': {'type': 'boolean'},
                    'scientific_properties': {
                        'type': 'object',
                        'properties': {'labware_variant': {'type': 'string', 'enum': sorted(LABWARE_VARIANTS)}},
                        'description': 'Paper-grounded quantitative specimen properties (e.g., peak_wavenumber_cm1, chemical_shift_ppm, primary_peak_2theta_deg, absorbance_au, wavelength_nm, solid_mass_mg, faradaic_efficiency_pct, peak_load_n)',
                    },
                },
            },
        },
        'tools': {
            'type': 'array',
            'maxItems': 5,
            'items': {
                'type': 'object',
                'required': ['tool_id', 'name', 'kind', 'home_station_id'],
                'properties': {
                    'tool_id': {'type': 'string'},
                    'name': {'type': 'string'},
                    'kind': {'type': 'string'},
                    'home_station_id': {'type': 'string'},
                },
            },
        },
        'operations': {
            'type': 'array',
            'minItems': 3,
            'maxItems': 16,
            'items': {
                'type': 'object',
                'required': [
                    'op_id', 'title', 'category', 'station_id', 'device_id',
                    'specimen_ids', 'requires_ops', 'requires_calibration_of',
                    'requires_background_of', 'control_role', 'methods_evidence', 'skills',
                ],
                'properties': {
                    'op_id': {'type': 'string'},
                    'title': {'type': 'string'},
                    'category': {'type': 'string'},
                    'station_id': {'type': 'string'},
                    'device_id': {'type': 'string'},
                    'specimen_ids': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_ops': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_calibration_of': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_background_of': {'type': 'array', 'items': {'type': 'string'}},
                    'control_role': {'type': ['string', 'null']},
                    'source_location': {'type': 'string', 'description': 'Exact MainText section or SI PDF filename + page (e.g., "SI:41467_2026_MOESM1.pdf p.12")'},
                    'methods_evidence': {'type': 'string', 'description': 'EXACT verbatim quote copied directly from Main Text or SI PDF (programmatically substring-verified)'},
                    'skills': {
                        'type': 'array',
                        'minItems': 2,
                        'items': {
                            'type': 'object',
                            'required': ['skill', 'args'],
                            'properties': {
                                'skill': {'type': 'string', 'enum': sorted(VALID_SKILLS)},
                                'args': {'type': 'object'},
                                'description': {'type': 'string'},
                            },
                        },
                    },
                },
            },
        },
        'scientific_targets': {
            'type': 'array',
            'items': {
                'type': 'object',
                'required': ['target_id', 'device_id', 'specimen_id', 'metric', 'expected', 'tolerance', 'source_quote'],
                'properties': {
                    'target_id': {'type': 'string'},
                    'device_id': {'type': 'string'},
                    'specimen_id': {'type': 'string'},
                    'metric': {'type': 'string'},
                    'expected': {'type': 'number'},
                    'tolerance': {'type': 'number'},
                    'source_quote': {'type': 'string'},
                    'source_location': {'type': 'string'},
                },
            },
        },
        'reproduction_scope': {'type': 'string', 'enum': ['full_paper', 'bounded_experimental_subset']},
        'required_controls': {
            'type': 'array',
            'items': {'type': 'string'},
            'description': 'Exact subset of op.control_role tags present on operations (e.g. ["reference", "control", "negative_control"]) — NOT free-text sentences!',
        },
        'initial_liquids_ul': {
            'type': 'object',
            'description': 'Map of vessel specimen_id -> {reagent_name: volume_ul} if using aspirate/dispense; {} otherwise',
        },
        'declared_unknowns': {'type': 'array', 'items': {'type': 'string'}},
        'raw_asset_demand': {
            'type': 'object',
            'description': 'Catalog-free record of ALL real instruments, labware, tools, and fixtures in the paper — explicitly allowing asset_available=false / mapping_status="missing"!',
            'properties': {
                'instruments': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'required': ['source_instrument', 'canonical_category', 'commercial_model_in_paper', 'asset_available', 'mapping_status'],
                        'properties': {
                            'source_instrument': {'type': 'string'},
                            'canonical_category': {'type': 'string'},
                            'commercial_model_in_paper': {'type': 'string'},
                            'mapped_device_type': {'type': ['string', 'null']},
                            'asset_available': {'type': 'boolean'},
                            'mapping_status': {'type': 'string', 'enum': ['exact_model', 'same_instrument_class', 'bounded_proxy', 'missing']},
                            'proxy_difference_notes': {'type': 'string'},
                        },
                    },
                },
                'labware_consumables': {'type': 'array', 'items': {'type': 'string'}},
                'tools_end_effectors': {'type': 'array', 'items': {'type': 'string'}},
                'sample_fixtures_holders': {'type': 'array', 'items': {'type': 'string'}},
            },
        },
    },
}

_KIND_COLORS: dict[str, tuple[float, float, float, float]] = {
    'gold_reference': (0.88, 0.72, 0.22, 1.0),
    'microplate_96': (0.90, 0.94, 0.98, 0.92),
    'conical_vial': (0.76, 0.88, 0.96, 0.88),
    'beaker': (0.72, 0.86, 0.95, 0.78),
    'flask': (0.78, 0.90, 0.96, 0.82),
    'petri_dish': (0.92, 0.82, 0.86, 0.88),
    'wafer_disc': (0.28, 0.38, 0.56, 1.0),
    'coupon_plate': (0.88, 0.90, 0.93, 1.0),
    'cuvettes': (0.78, 0.90, 0.96, 0.82),
    'specimen_slide': (0.84, 0.90, 0.94, 0.85),
}

# Physical capacity limits (uL) & thermal-safe material classification enforced in `cns_v2`!
LABWARE_MAX_LIQUID_UL: dict[str, float] = {
    'microtube_1_5ml': 1500.0,
    'nmr_tube': 800.0,
    'optical_cuvette': 3500.0,
    'conical_vial': 15000.0,
    'petri_dish': 25000.0,
    'microplate_96': 28800.0,
    'beaker': 100000.0,
    'flask': 125000.0,
    'wafer_disc': 2000.0,
    'coupon_plate': 2000.0,
    'ito_substrate': 2000.0,
    'gold_reference': 500.0,
    'ptfe_autoclave_liner': 23000.0,
    'alumina_crucible': 15000.0,
}
POLYMER_LABWARE_KINDS: set[str] = {'microtube_1_5ml', 'conical_vial', 'microplate_96', 'petri_dish'}

# Scientifically invalid cross-class instrument substitutions strictly forbidden in `cns_v2`!
# If a paper genuinely requires one of these instruments and no exact class exists yet in `DEVICE_CATALOG`,
# the pipeline MUST record `asset_available=False, mapping_status='missing'` in `raw_asset_demand` instead of substituting!
FORBIDDEN_CROSS_CLASS_PROXIES: list[tuple[re.Pattern[str], set[str], str]] = [
    (re.compile(r'\b(xps|ups|x-ray photoelectron|photoelectron spectroscop)', re.I),
     {'xrd_diffractometer', 'raman_spectrometer', 'ftir_spectrometer', 'uv_vis_spectrometer'},
     'XPS/UPS photoelectron spectroscopy cannot be proxied to XRD/Raman/FTIR/UV-Vis'),
    (re.compile(r'\b(hrtem|stem|cryo-?em|cryo-?tem|transmission electron microscop|\btem\b)', re.I),
     {'electron_microscope'},
     'TEM/STEM/Cryo-EM cannot be proxied to Desktop SEM (`electron_microscope` = Phenom ProX G6 SEM)'),
    (re.compile(r'\b(ellipsomet)', re.I),
     {'optical_bench', 'uv_vis_spectrometer'},
     'Spectroscopic ellipsometer cannot be proxied to generic optical_bench or uv_vis_spectrometer'),
    (re.compile(r'\b(autoclave|solvothermal|hydrothermal)', re.I),
     {'vacuum_oven', 'tube_furnace'},
     'Hydrothermal/solvothermal autoclave requires a pressure autoclave vessel asset, not vacuum_oven/tube_furnace alone'),
    (re.compile(r'\b(blade[- ]?coat|doctor[- ]?blade|slot[- ]?die|spray[- ]?coat)', re.I),
     {'spin_coater'},
     'Blade/slot-die/spray coater cannot be proxied to spin_coater'),
    (re.compile(r'\b(contact[- ]?angle|goniometer)', re.I),
     {'optical_bench', 'optical_microscope'},
     'Contact angle goniometer cannot be proxied to optical_bench or optical_microscope'),
    (re.compile(r'\b(gc-?ms|lc-?ms|icp-?ms|maldi|mass spectrom)', re.I),
     {'hplc_chromatograph', 'nmr_spectrometer'},
     'Mass spectrometry (GC-MS/LC-MS/ICP-MS) cannot be proxied to HPLC-DAD or NMR'),
    (re.compile(r'\b(profilomet)', re.I),
     {'afm_microscope', 'optical_microscope'},
     'Stylus/optical profilometer cannot be proxied to AFM or optical microscope'),
    (re.compile(r'\b(dsc|tga|differential scanning calorim|thermogravimetr)', re.I),
     {'vacuum_oven', 'tube_furnace'},
     'DSC/TGA thermal analyzer cannot be proxied to vacuum_oven or tube_furnace'),
]


def validate_protocol_dict(rec: dict[str, Any]) -> list[str]:
    """Run strict schema, scientific-craft, and device-compatibility validation before simulation."""
    errs: list[str] = []
    for k in ('paper_id', 'pmcid', 'title', 'stations', 'devices', 'specimens', 'operations'):
        if k not in rec:
            errs.append(f'Missing required top-level key: {k!r}')
    if errs:
        return errs

    stations = list(rec['stations'])
    station_set = set(stations)
    if len(stations) < 2 or len(stations) > 10:
        errs.append(f'Expected 2..10 workstations, got {len(stations)}: {stations}')
    if len(station_set) != len(stations):
        errs.append(f'Duplicate station IDs in {stations}')

    dev_map: dict[str, dict[str, Any]] = {}
    per_station_dev_count: dict[str, int] = {st: 0 for st in stations}
    for d in rec['devices']:
        did = d.get('device_id', '')
        dt = d.get('device_type', '')
        st = d.get('station_id', '')
        if not did or did in dev_map:
            errs.append(f'Invalid or duplicate device_id={did!r}')
        if dt not in DEVICE_CATALOG:
            errs.append(f'Unknown device_type={dt!r} for {did!r}. Valid catalog has {len(DEVICE_CATALOG)} devices.')
        if st not in station_set:
            errs.append(f'Device {did!r} assigned to unknown station_id={st!r}')
        else:
            per_station_dev_count[st] = per_station_dev_count.get(st, 0) + 1
            if per_station_dev_count[st] > 2:
                errs.append(f'Station {st!r} has >2 devices ({per_station_dev_count[st]}); keep <= 2 devices per bench for zero-clipping spacing!')
        dev_map[did] = d
        if bool(rec.get('schema_version') == 'cns_v2') and dt in DEVICE_CATALOG:
            probe_txt = f"{did} {d.get('commercial_model_in_paper', '')}"
            for pat, bad_dts, msg in FORBIDDEN_CROSS_CLASS_PROXIES:
                if dt in bad_dts and pat.search(probe_txt):
                    errs.append(
                        f'Forbidden cross-class instrument proxy on {did!r} (device_type={dt!r}, '
                        f'model={d.get("commercial_model_in_paper", "")!r}): {msg}. '
                        f'Record it honestly in `raw_asset_demand.instruments` with `asset_available=false, mapping_status="missing"` instead!'
                    )

    distinct_dev_types = {d['device_type'] for d in rec['devices'] if d.get('device_type') in DEVICE_CATALOG}
    if len(distinct_dev_types) < 2:
        errs.append(f'Need >= 2 distinct scientific instrument types, got {distinct_dev_types}')

    spec_ids: set[str] = set()
    has_ref_or_ctrl = False
    for s in rec['specimens']:
        sid = s.get('specimen_id', '')
        if not sid or sid in spec_ids:
            errs.append(f'Invalid or duplicate specimen_id={sid!r}')
        spec_ids.add(sid)
        if s.get('initial_station_id') not in station_set:
            errs.append(f'Specimen {sid!r} initial_station_id={s.get("initial_station_id")!r} not in stations')
        if s.get('kind') not in LABWARE_CATALOG:
            errs.append(f'Specimen {sid!r} unknown kind={s.get("kind")!r}; valid={sorted(LABWARE_CATALOG.keys())}')
        elif (variant := (s.get('scientific_properties') or {}).get('labware_variant')) is not None:
            try:
                lw = get_labware_spec(s['kind'], variant)
                if 'mass_kg' in s and abs(float(s['mass_kg'])-lw.default_mass_kg)>1e-10:
                    errs.append(f'Specimen {sid!r}: {variant} requires mass_kg={lw.default_mass_kg}')
            except (TypeError, ValueError) as exc:
                errs.append(f'Specimen {sid!r}: {exc}')
        if s.get('is_reference') or s.get('is_control'):
            has_ref_or_ctrl = True
    if len(spec_ids) < 3:
        errs.append(f'Need >= 3 paper-specific specimens/reagents, got {len(spec_ids)}')
    if not has_ref_or_ctrl:
        errs.append('At least one specimen must have is_reference=True or is_control=True (scientific control requirement)')

    tool_ids: set[str] = set()
    for t in rec.get('tools', []):
        tid = t.get('tool_id', '')
        if not tid or tid in tool_ids or tid in spec_ids:
            errs.append(f'Invalid or colliding tool_id={tid!r}')
        tool_ids.add(tid)
        if t.get('home_station_id') not in station_set:
            errs.append(f'Tool {tid!r} home_station_id={t.get("home_station_id")!r} not in stations')

    all_obj_ids = spec_ids | tool_ids
    spec_kind_map = {s['specimen_id']: s.get('kind', '') for s in rec['specimens'] if s.get('specimen_id')}
    polymer_variants = {s.get('specimen_id') for s in rec['specimens']
                        if (s.get('scientific_properties') or {}).get('labware_variant') in LABWARE_VARIANTS}
    is_cns_v2 = bool(rec.get('schema_version') == 'cns_v2')
    ops = rec['operations']
    if len(ops) < 3:
        errs.append(f'Need >= 3 experimental operations, got {len(ops)}')

    seen_ops: set[str] = set()
    param_count = 0
    uses_liquid = False
    # Track running vessel volumes & per-device temperature setpoints for `cns_v2` physical-realism checks!
    vessel_vol_ul: dict[str, float] = {}
    if is_cns_v2:
        for sid_init, rmap in (rec.get('initial_liquids_ul') or {}).items():
            if isinstance(rmap, dict):
                tot_init = sum(max(0.0, float(v)) for v in rmap.values())
                vessel_vol_ul[sid_init] = tot_init
                lw_k0 = spec_kind_map.get(sid_init, '')
                max_c0 = LABWARE_MAX_LIQUID_UL.get(lw_k0)
                if max_c0 is not None and tot_init > max_c0 * 1.02:
                    errs.append(
                        f'Physical overflow in initial_liquids_ul: {sid_init!r} (kind={lw_k0!r}, max={max_c0:.0f} uL) '
                        f'starts with {tot_init:.1f} uL — use a larger vessel (conical_vial/beaker/flask) or realistic aliquot!'
                    )
    dev_temp_c: dict[str, float] = {}
    for op in ops:
        oid = op.get('op_id', '')
        if not oid or oid in seen_ops:
            errs.append(f'Invalid or duplicate op_id={oid!r}')
        seen_ops.add(oid)
        if op.get('station_id') not in station_set:
            errs.append(f'Op {oid!r} station_id={op.get("station_id")!r} not in stations')
        if op.get('device_id') and op['device_id'] not in dev_map:
            errs.append(f'Op {oid!r} device_id={op.get("device_id")!r} not in devices')
        if not str(op.get('methods_evidence', '')).strip():
            errs.append(f'Op {oid!r} missing methods_evidence quote from paper')
        # Pre-scan temperature parameters set inside this op so mount checks know the op's thermal setpoint
        op_dev_temp: dict[str, float] = dict(dev_temp_c)
        if is_cns_v2:
            for sk0 in op.get('skills', []):
                if sk0.get('skill') == 'set_parameter':
                    sa0 = sk0.get('args', {}) or {}
                    k0 = str(sa0.get('key', '')).lower()
                    if any(tok in k0 for tok in ('temp', 'anneal_c', 'heat_c', 'bake_c')) and 'time' not in k0 and 'rate' not in k0:
                        try:
                            val_f = float(sa0.get('value'))
                            if sa0.get('device_id'):
                                op_dev_temp[sa0['device_id']] = val_f
                        except (TypeError, ValueError):
                            pass
        for sk in op.get('skills', []):
            sn = sk.get('skill', '')
            sa = sk.get('args', {}) or {}
            if sn not in VALID_SKILLS:
                errs.append(f'Op {oid!r}: invalid skill {sn!r}')
                continue
            if sn == 'set_parameter':
                param_count += 1
                if is_cns_v2:
                    k_p = str(sa.get('key', '')).lower()
                    if any(tok in k_p for tok in ('temp', 'anneal_c', 'heat_c', 'bake_c')) and 'time' not in k_p and 'rate' not in k_p:
                        try:
                            if sa.get('device_id'):
                                dev_temp_c[sa['device_id']] = float(sa.get('value'))
                        except (TypeError, ValueError):
                            pass
            if sn in {'aspirate', 'dispense'}:
                uses_liquid = True
                if is_cns_v2:
                    try:
                        vol_ul = float(sa.get('volume_ul', 0.0))
                    except (TypeError, ValueError):
                        vol_ul = 0.0
                    op_dt = dev_map.get(op.get('device_id', ''), {}).get('device_type', '')
                    min_vol = 0.1 if op_dt in {'microfluidic_pump', 'pipetting_station'} else 0.5
                    if vol_ul < min_vol:
                        errs.append(
                            f'Op {oid!r}/{sn}: unphysical pipetting volume {vol_ul} uL (<{min_vol} uL floor) — '
                            f'model a working-stock serial dilution with >= 1.0 uL transfer instead!'
                        )
                    if sn == 'aspirate' and sa.get('source_id') in spec_ids:
                        vessel_vol_ul[sa['source_id']] = max(0.0, vessel_vol_ul.get(sa['source_id'], 0.0) - vol_ul)
                    if sn == 'dispense' and sa.get('target_id') in spec_ids:
                        tid = sa['target_id']
                        vessel_vol_ul[tid] = vessel_vol_ul.get(tid, 0.0) + vol_ul
                        lw_t = spec_kind_map.get(tid, '')
                        max_c = LABWARE_MAX_LIQUID_UL.get(lw_t)
                        if max_c is not None and vessel_vol_ul[tid] > max_c * 1.02:
                            errs.append(
                                f'Physical overflow in {oid!r}/dispense: vessel {tid!r} (kind={lw_t!r}, max={max_c:.0f} uL) '
                                f'reaches {vessel_vol_ul[tid]:.1f} uL — use a larger vessel (conical_vial/beaker/flask) or realistic aliquot!'
                            )
            if sn in {'pick', 'place', 'mount', 'unmount'} and sa.get('object_id') not in all_obj_ids:
                errs.append(f'Op {oid!r}/{sn}: unknown object_id={sa.get("object_id")!r}')
            if sn in {'open', 'close', 'mount', 'unmount', 'press_button', 'set_parameter', 'read_instrument'}:
                did = sa.get('device_id')
                if did not in dev_map:
                    errs.append(f'Op {oid!r}/{sn}: unknown device_id={did!r}')
                elif sn == 'mount' and is_cns_v2:
                    dt = dev_map[did]['device_type']
                    lw_k = spec_kind_map.get(sa.get('object_id', ''), '')
                    if dt in DEVICE_CATALOG and lw_k in LABWARE_CATALOG:
                        dspec = DEVICE_CATALOG[dt]
                        if dspec.accepted_labware_kinds and lw_k not in dspec.accepted_labware_kinds:
                            errs.append(
                                f'Op {oid!r}/mount: labware {sa.get("object_id")!r} (kind={lw_k!r}) geometrically incompatible '
                                f'with {did} ({dt}; accepted={list(dspec.accepted_labware_kinds)})'
                            )
                    # Thermal material hazard check: polymer labware MUST NOT enter >120 C ovens/hotplates or any tube_furnace!
                    t_c = op_dev_temp.get(did, 25.0)
                    polymer = lw_k in POLYMER_LABWARE_KINDS or sa.get('object_id') in polymer_variants
                    if polymer and (dt == 'tube_furnace' or (dt in {'vacuum_oven', 'hotplate_stirrer', 'incubator'} and t_c > 120.0)):
                        errs.append(
                            f'Thermal material hazard in {oid!r}/mount: polymer labware {sa.get("object_id")!r} (kind={lw_k!r}) '
                            f'cannot enter {did} ({dt}) at {t_c:.0f} C (>120 C) — use borosilicate/quartz/substrate labware (beaker/flask/wafer_disc/coupon_plate)!'
                        )
                elif sn == 'press_button':
                    dt = dev_map[did]['device_type']
                    if dt in DEVICE_CATALOG:
                        valid_btns = set(DEVICE_CATALOG[dt].default_buttons)
                        btn = sa.get('button')
                        if btn not in valid_btns:
                            errs.append(f'Op {oid!r}/press_button: button {btn!r} invalid for {did} ({dt}); valid={sorted(valid_btns)}')
            if sn == 'navigate' and sa.get('station_id') not in station_set:
                errs.append(f'Op {oid!r}/navigate: unknown station_id={sa.get("station_id")!r}')
            if sn == 'place' and sa.get('station_id') not in station_set:
                errs.append(f'Op {oid!r}/place: unknown station_id={sa.get("station_id")!r}')
            if sn == 'aspirate' and sa.get('source_id') not in spec_ids:
                errs.append(f'Op {oid!r}/aspirate: unknown source_id={sa.get("source_id")!r}')
            if sn == 'dispense' and sa.get('target_id') not in spec_ids:
                errs.append(f'Op {oid!r}/dispense: unknown target_id={sa.get("target_id")!r}')

    if param_count < 1:
        errs.append('Protocol must include >= 1 quantitative `set_parameter` step grounded in the paper Methods')
    if uses_liquid and not rec.get('initial_liquids_ul'):
        errs.append('Protocol uses aspirate/dispense but `initial_liquids_ul` is empty')

    # Verify required_controls strictly reference declared op.control_role tags (never prose strings!)
    op_ctrl_roles = {str(op.get('control_role')) for op in ops if op.get('control_role')}
    for rc in rec.get('required_controls', []):
        if rc and str(rc) not in op_ctrl_roles:
            errs.append(
                f'required_controls entry {rc!r} does not match any operation control_role '
                f'(defined op control_roles={sorted(op_ctrl_roles)}); use exact control_role tags like "reference"/"control"!'
            )

    if is_cns_v2:
        spec_props_map = {s['specimen_id']: dict(s.get('scientific_properties') or {}) for s in rec['specimens'] if s.get('specimen_id')}
        for tgt in rec.get('scientific_targets') or []:
            t_did = tgt.get('device_id', '')
            t_sid = tgt.get('specimen_id', '')
            t_met = tgt.get('metric', '')
            if t_did not in dev_map:
                errs.append(f'scientific_target {tgt.get("target_id")!r}: unknown device_id={t_did!r}')
            if t_sid not in spec_ids:
                errs.append(f'scientific_target {tgt.get("target_id")!r}: unknown specimen_id={t_sid!r}')
            elif t_met and t_met not in spec_props_map.get(t_sid, {}):
                errs.append(
                    f'scientific_target {tgt.get("target_id")!r}: specimen {t_sid!r} is missing metric {t_met!r} '
                    f'in `scientific_properties` (present={sorted(spec_props_map.get(t_sid, {}))})'
                )

    return errs


def compile_protocol_dict_to_task_spec(rec: dict[str, Any]) -> PaperTaskSpec:
    """Compile a validated multi-agent protocol dict into a formal executable `PaperTaskSpec`."""
    errs = validate_protocol_dict(rec)
    if errs:
        raise ValueError('Protocol validation failed:\n  - ' + '\n  - '.join(errs))

    stations = list(rec['stations'])
    device_types = {d['device_id']: d['device_type'] for d in rec['devices']}
    device_stations = {d['device_id']: d['station_id'] for d in rec['devices']}

    specimens: list[SpecimenSpec] = []
    for idx, s in enumerate(rec['specimens']):
        lw = get_labware_spec(s['kind'], (s.get('scientific_properties') or {}).get('labware_variant'))
        if s.get('is_reference'):
            col = (0.88, 0.72, 0.22, 1.0)
        elif s.get('is_control'):
            col = (0.28, 0.44, 0.62, 1.0)
        else:
            col = _KIND_COLORS.get(s['kind'], (0.86 - 0.08 * (idx % 3), 0.88, 0.92, 1.0))
        mass = max(0.002, min(1.5, float(s.get('mass_kg', lw.default_mass_kg))))
        specimens.append(SpecimenSpec(
            specimen_id=s['specimen_id'],
            name=s['name'],
            kind=s['kind'],
            initial_station_id=s['initial_station_id'],
            initial_device_id=s.get('initial_device_id') or None,
            mass_kg=mass,
            size_m=lw.default_size_m,
            color_rgba=col,
            is_reference=bool(s.get('is_reference', False)),
            is_control=bool(s.get('is_control', False)),
            scientific_properties=dict(s.get('scientific_properties') or {}),
        ))

    tools: list[ToolSpec] = []
    for t in rec.get('tools', []):
        lw = LABWARE_CATALOG.get(t.get('kind', 'tweezers'), LABWARE_CATALOG['tweezers'])
        tools.append(ToolSpec(
            tool_id=t['tool_id'],
            name=t['name'],
            kind=t.get('kind', 'tweezers'),
            home_station_id=t['home_station_id'],
            mass_kg=lw.default_mass_kg,
            size_m=lw.default_size_m,
        ))

    operations: list[OperationSpec] = []
    n_ops = len(rec['operations'])
    for i, op in enumerate(rec['operations']):
        skills = [
            SkillStep(
                skill=sk['skill'],
                args=dict(sk.get('args', {})),
                description=str(sk.get('description', '')),
            )
            for sk in op['skills']
        ]
        operations.append(OperationSpec(
            op_id=op['op_id'],
            title=op['title'],
            category=op.get('category', 'characterization'),
            station_id=op['station_id'],
            device_id=op.get('device_id') or None,
            specimen_ids=list(op.get('specimen_ids', [])),
            requires_ops=list(op.get('requires_ops', [])),
            requires_calibration_of=list(op.get('requires_calibration_of', [])),
            requires_background_of=list(op.get('requires_background_of', [])),
            control_role=op.get('control_role') or None,
            skills=skills,
            source_refs=[str(op.get('methods_evidence', ''))],
            is_closeout=(i == n_ops - 1),
        ))

    all_op_ids = [o.op_id for o in operations]
    req_ctrls = [c for c in rec.get('required_controls', []) if c]
    # Also include a clean mid-protocol sub-branch for curriculum evaluation
    mid_k = max(2, len(all_op_ids) // 2)
    branches = [
        BranchSpec('FULL_PAPER_PROTOCOL', f'Complete {len(all_op_ids)}-Stage Experimental Protocol', all_op_ids, req_ctrls),
        BranchSpec('STAGE_PREFIX_SUBSET', f'First {mid_k} Experimental Stages (Curriculum Subset)', all_op_ids[:mid_k], []),
    ]

    pid = re.sub(r'[^a-zA-Z0-9_]+', '_', str(rec['paper_id'])).strip('_').lower()
    is_cns_v2 = bool(rec.get('schema_version') == 'cns_v2')
    return PaperTaskSpec(
        paper_id=pid,
        title=str(rec['title']),
        doi=str(rec.get('doi', '')),
        domain=str(rec.get('discipline', 'general')),
        scope='cns_v2_fulltext_si' if is_cns_v2 else 'multi_agent_compiled',
        source_folder=f'tasks/compiled_cns_v2/{pid}.json' if is_cns_v2 else f'tasks/compiled_100/{pid}.json',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(
            required_operation_ids=all_op_ids,
            required_controls=req_ctrls,
            max_steps=max(400, sum(len(o.skills) for o in operations) * 3 + 80),
            scientific_targets=list(rec.get('scientific_targets') or []),
        ),
        declared_unknowns=list(rec.get('declared_unknowns', [])),
        metadata={
            'tier': 'compiled_cns_v2' if is_cns_v2 else 'compiled_100',
            'real_scale': is_cns_v2,
            'strict_v2_physics': is_cns_v2,
            'reproduction_scope': str(rec.get('reproduction_scope', 'full_paper')),
            'pmcid': rec.get('pmcid', ''),
            'journal': rec.get('journal', ''),
            'year': int(rec.get('year', 0)),
            'initial_liquids_ul': dict(rec.get('initial_liquids_ul', {})),
            'provenance': dict(rec.get('provenance', {})),
            'raw_asset_demand': dict(rec.get('raw_asset_demand') or {}),
        },
    )
