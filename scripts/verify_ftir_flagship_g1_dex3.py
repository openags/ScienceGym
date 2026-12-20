#!/usr/bin/env python3
"""Check two independent 12-stage FTIR reference runs and their native replays.

  python scripts/verify_ftir_flagship_g1_dex3.py --continuous-run LIVE1 REPLAY1.json \
    --continuous-run LIVE2 REPLAY2.json

Without --continuous-run, run the separate Phase 2 component suite:
Unitree G1 29-DoF + dual Dex3 with nine accessory contracts, tray support,
passive door contact, scientific-target controls and dual-view video.

Run on 4090 (MuJoCo 3.16 EGL):
  MUJOCO_GL=egl SCIENCEGYM_LAB_MESHES=/home/amax/data/media/xyl_ps/scigym/lab_meshes_extracted \
    python scripts/verify_ftir_flagship_g1_dex3.py --out-dir /tmp/ftir_flagship_g1_dex3
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from zipfile import BadZipFile, ZipFile
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


from sciencegym.assets.labware_catalog import get_labware_spec, load_labware_asset_contract
from sciencegym.backends.mujoco_backend import compile_scene_to_mjcf
from sciencegym.embodiments.catalog import create_embodiment
from sciencegym.env.sciencegym_env import make_env
from sciencegym.schema.paper_compiler import build_lab_scene_ir
from sciencegym.schema.task_spec import (
    BranchSpec,
    ContractSpec,
    OperationSpec,
    PaperTaskSpec,
    SkillStep,
    SpecimenSpec,
    ToolSpec,
)

FTIR_9_INTERACTIVE_KINDS = [
    'sample_tray_box',
    'sample_retaining_ring',
    'sample_clamp_clip',
    'coupon_plate',
    'gold_reference',
    'wafer_disc',
    'tweezers',
    'vacuum_pen',
    'optical_cleaning_kit',
]


def build_ftir_flagship_spec(*, bind_white_peak_cm1: float | None = 1623.0) -> PaperTaskSpec:
    """Build a component fixture with nine accessory types and synthetic spectra."""
    white_props = {'peak_wavenumber_cm1': bind_white_peak_cm1} if bind_white_peak_cm1 is not None else {}
    black_props = {'peak_wavenumber_cm1': 1120.0}

    specimens = [
        SpecimenSpec('spec_gold_ref', 'Labsphere Infragold Diffuse Reference Standard', 'gold_reference', 'ws_prep',
                     size_m=get_labware_spec('gold_reference').default_size_m, is_reference=True),
        SpecimenSpec('spec_witness_white', 'Radiative-Cooling Witness Coupon (White)', 'coupon_plate', 'ws_prep',
                     size_m=get_labware_spec('coupon_plate').default_size_m, scientific_properties=white_props),
        SpecimenSpec('spec_witness_black', 'Black Reference Control Coupon', 'coupon_plate', 'ws_prep',
                     size_m=get_labware_spec('coupon_plate').default_size_m, is_control=True, scientific_properties=black_props),
        SpecimenSpec('spec_si_wafer', 'Prime Silicon Metrology Wafer', 'wafer_disc', 'ws_prep',
                     size_m=get_labware_spec('wafer_disc').default_size_m),
        SpecimenSpec('fix_sample_tray', 'ESD 2x2 Sample Coupon Carrier Tray', 'sample_tray_box', 'ws_prep',
                     size_m=get_labware_spec('sample_tray_box').default_size_m),
        SpecimenSpec('fix_retaining_ring', 'PIKE IntegratIR Optical Port Retaining Ring', 'sample_retaining_ring', 'ws_prep',
                     size_m=get_labware_spec('sample_retaining_ring').default_size_m),
        SpecimenSpec('fix_sample_clamp', 'Optical Hold-Down Spring Clamp', 'sample_clamp_clip', 'ws_prep',
                     size_m=get_labware_spec('sample_clamp_clip').default_size_m),
    ]
    tools = [
        ToolSpec('tool_tweezers', 'Dumont Style 3C Precision Wafer Tweezers', 'tweezers', 'ws_prep',
                 size_m=get_labware_spec('tweezers').default_size_m),
        ToolSpec('tool_vac_pen', 'Virtual Industries ESD Vacuum Pickup Pen', 'vacuum_pen', 'ws_prep',
                 size_m=get_labware_spec('vacuum_pen').default_size_m),
        ToolSpec('tool_optics_blower', 'Cleanroom N2 Optics Dust-Purge Blower', 'optical_cleaning_kit', 'ws_prep',
                 size_m=get_labware_spec('optical_cleaning_kit').default_size_m),
    ]

    ops = [
        OperationSpec(
            op_id='op_01_gold_background',
            title='Infragold Mid-IR Background Acquisition (Nicolet 6700 + IntegratIR)',
            category='calibration',
            station_id='ws_ftir',
            device_id='dev_ftir',
            specimen_ids=['spec_gold_ref'],
            control_role='reference',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('pick', {'object_id': 'spec_gold_ref'}),
                SkillStep('navigate', {'station_id': 'ws_ftir'}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('mount', {'object_id': 'spec_gold_ref', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('set_parameter', {'device_id': 'dev_ftir', 'key': 'scans', 'value': 64}),
                SkillStep('press_button', {'device_id': 'dev_ftir', 'button': 'BACKGROUND'}),
                SkillStep('wait_process', {'duration_s': 1.5}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('unmount', {'object_id': 'spec_gold_ref', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('place', {'object_id': 'spec_gold_ref', 'station_id': 'ws_prep'}),
            ],
        ),
        OperationSpec(
            op_id='op_02_white_witness_ftir',
            title='Radiative-Cooling White Witness Coupon FTIR Reflectance Scan',
            category='characterization',
            station_id='ws_ftir',
            device_id='dev_ftir',
            specimen_ids=['spec_witness_white'],
            requires_ops=['op_01_gold_background'],
            requires_background_of=['dev_ftir'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('pick', {'object_id': 'spec_witness_white'}),
                SkillStep('navigate', {'station_id': 'ws_ftir'}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('mount', {'object_id': 'spec_witness_white', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('press_button', {'device_id': 'dev_ftir', 'button': 'SAMPLE'}),
                SkillStep('wait_process', {'duration_s': 1.5}),
                SkillStep('read_instrument', {'device_id': 'dev_ftir'}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('unmount', {'object_id': 'spec_witness_white', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('place', {'object_id': 'spec_witness_white', 'station_id': 'ws_prep'}),
            ],
        ),
        OperationSpec(
            op_id='op_03_black_control_ftir',
            title='Black Control Coupon FTIR Reference Verification & Closeout',
            category='characterization',
            station_id='ws_ftir',
            device_id='dev_ftir',
            specimen_ids=['spec_witness_black'],
            requires_ops=['op_02_white_witness_ftir'],
            requires_background_of=['dev_ftir'],
            control_role='control',
            is_closeout=True,
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('pick', {'object_id': 'spec_witness_black'}),
                SkillStep('navigate', {'station_id': 'ws_ftir'}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('mount', {'object_id': 'spec_witness_black', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('press_button', {'device_id': 'dev_ftir', 'button': 'SAMPLE'}),
                SkillStep('wait_process', {'duration_s': 1.5}),
                SkillStep('read_instrument', {'device_id': 'dev_ftir'}),
                SkillStep('open', {'device_id': 'dev_ftir'}),
                SkillStep('unmount', {'object_id': 'spec_witness_black', 'device_id': 'dev_ftir'}),
                SkillStep('close', {'device_id': 'dev_ftir'}),
                SkillStep('navigate', {'station_id': 'ws_prep'}),
                SkillStep('place', {'object_id': 'spec_witness_black', 'station_id': 'ws_prep'}),
            ],
        ),
    ]

    return PaperTaskSpec(
        paper_id='flagship_ftir_g1_dex3_standard',
        title='FTIR Component Fixture (Unitree G1 29DoF + Dual Dex3 + Nine Accessory Types)',
        doi='10.1038/sciencegym-ftir-flagship-standard',
        domain='acoustics_thermal_cryo',
        scope='cns_v2_fulltext_si',
        source_folder='scripts/verify_ftir_flagship_g1_dex3.py',
        stations=['ws_prep', 'ws_ftir'],
        device_types={'dev_ftir': 'ftir_spectrometer', 'dev_prep': 'storage_workbench'},
        device_stations={'dev_ftir': 'ws_ftir', 'dev_prep': 'ws_prep'},
        specimens=specimens,
        tools=tools,
        operations=ops,
        branches=[BranchSpec('FULL_FTIR_FLAGSHIP', 'Synthetic Spectral Controls', [o.op_id for o in ops], ['reference', 'control'])],
        contract=ContractSpec(
            required_operation_ids=[o.op_id for o in ops],
            required_controls=['reference', 'control'],
            max_steps=160,
            scientific_targets=[
                {
                    'target_id': 'tgt_white_peak_1623',
                    'device_id': 'dev_ftir',
                    'specimen_id': 'spec_witness_white',
                    'metric': 'peak_wavenumber_cm1',
                    'expected': 1623.0,
                    'tolerance': 15.0,
                    'source_quote': 'FTIR peak at 1623 cm-1',
                },
                {
                    'target_id': 'tgt_black_ctrl_1120',
                    'device_id': 'dev_ftir',
                    'specimen_id': 'spec_witness_black',
                    'metric': 'peak_wavenumber_cm1',
                    'expected': 1120.0,
                    'tolerance': 15.0,
                    'source_quote': 'Control coupon baseline peak 1120 cm-1',
                },
            ],
        ),
        metadata={'real_scale': True, 'strict_v2_physics': True},
    )


def check_accessory_contract(kind, art):
    if not art or art.get('kind') != kind:
        raise ValueError(f'Missing or mismatched CAD contract: {kind}')
    dims = np.asarray(art.get('real_dimensions_m'), dtype=float)
    expected = get_labware_spec(kind).default_size_m
    if dims.shape != (3,) or not np.allclose(dims, expected, rtol=0, atol=1e-9):
        raise ValueError(f'Non-unit catalog scale: {kind} {dims} vs {expected}')
    paths = [(Path(art['_mesh_root']) / sub['obj']).resolve() for sub in art['submeshes']]
    if len(set(paths)) < 2 or any(not f.is_file() or not f.stat().st_size for f in paths):
        raise ValueError(f'Incomplete multi-part mesh: {kind}')


def check_pocket_seating(center, half_extents, boxes, floor_force_n):
    """Test tray-local gold box bounds and support, not just one world height."""
    bounds = {b['name']: (np.subtract(b['pos'], b['half_size']),
                          np.add(b['pos'], b['half_size'])) for b in boxes}
    low = np.array([bounds['tray_wall_west'][1][0], bounds['tray_wall_south'][1][1]])
    high = np.array([bounds['tray_divider_y'][0][0], bounds['tray_divider_x'][0][1]])
    floor_z = bounds['tray_floor_slab'][1][2]
    bottom = center[2] - half_extents[2]
    # Allow half a millimetre of solver compliance at the support surface.
    if not (np.all(center[:2] - half_extents[:2] >= low)
            and np.all(center[:2] + half_extents[:2] <= high)
            and abs(bottom - floor_z) <= 0.0005
            and math.isfinite(floor_force_n) and floor_force_n > 0):
        raise ValueError(f'Gold outside pocket or unsupported: {center=}, {bottom=}, {floor_z=}, {floor_force_n=}')
    return float(bottom - floor_z)


def hand_push_force(contacts, door_gid, right_hand_gids):
    """Count a solver step once and exclude arm, body and opposite-hand contacts."""
    peak = 0.0
    for g1, g2, normal in contacts:
        if ((g1 == door_gid and g2 in right_hand_gids)
                or (g2 == door_gid and g1 in right_hand_gids)):
            peak = max(peak, normal)
    return peak


def check_compiled_accessories(m, spec, scene, loaded):
    import mujoco
    kinds = {v.specimen_id: v.kind for v in spec.specimens}
    kinds.update({v.tool_id: v.kind for v in spec.tools})
    if len(scene.objects) != 10 or {o.object_id for o in scene.objects} != set(kinds) or set(kinds.values()) != set(loaded):
        raise ValueError('Expected ten objects across nine FTIR accessory kinds')
    for o in scene.objects:
        contract = loaded[kinds[o.object_id]]
        if not np.allclose(o.size_m, contract['real_dimensions_m'], atol=1e-9, rtol=0):
            raise ValueError(f'Unexpected scale for {o.object_id}')
        for i in range(contract['n_submeshes']):
            geom = m.geom(f'{o.object_id}_cad_{i:02d}')
            mesh = m.mesh(f'lw_{o.object_id}_m{i:02d}')
            if (geom.type[0] != mujoco.mjtGeom.mjGEOM_MESH or geom.dataid[0] != mesh.id
                    or not np.allclose(m.mesh_scale[mesh.id], 1, rtol=0, atol=1e-9)
                    or geom.contype[0] or geom.conaffinity[0]):
                raise ValueError(f'Invalid visual mesh binding: {geom.name}')


def tool_contact_audit(model):
    """Check the compiled geometry against the 12-stage controller's contact assumptions.

    No pose calibration, motion, manufacturer dimensions or vacuum performance
    are inferred from names or mesh bounds. A pass here would still need replay.
    """
    import mujoco

    # check_reduced_tool_contact_response.py uses two independently moving tips.
    # held_pen_kinematics.py and vacuum_cup_compliance.py require a barrel and eight rim contacts.
    tools = {
        'tool_tweezers': ('negative_steel_arm_22', 'positive_steel_arm_22'),
        'tool_vac_pen': ('vacuum_pen_barrel', *(f'vacuum_pen_lip_{i}' for i in range(8))),
    }
    report = {}
    for oid, required in tools.items():
        root = model.body('obj_' + oid).id
        descendants = {root}
        for bid in range(root + 1, model.nbody):
            if int(model.body_parentid[bid]) in descendants:
                descendants.add(bid)
        contacts = {
            model.geom(i).name: model.geom(i) for i in range(model.ngeom)
            if int(model.geom_bodyid[i]) in descendants
            and (model.geom_contype[i] or model.geom_conaffinity[i])
        }
        missing = sorted(set(required) - contacts.keys())
        failures = ['missing_named_contact_surfaces'] if missing else []
        box = contacts.get(oid)
        size = None
        if len(contacts) == 1 and box is not None and box.type[0] == mujoco.mjtGeom.mjGEOM_BOX:
            size = (2 * box.size).tolist()
            failures.append('single_rigid_box')
        result = dict(active_contact_geoms=sorted(contacts), missing=missing,
                      sole_box_dimensions_m=size, incompatibilities=failures)
        if oid == 'tool_tweezers':
            result['required_interface'] = 'two compliant tips with measurable gap and separate loads'
            if not missing and len({int(contacts[n].bodyid[0]) for n in required}) != 2:
                failures.append('rigidly_linked_tips')
        else:
            # fit_vacuum_pen_grasp.py assumes a 7.3 mm radius at its grip section.
            # The catalog pen longitudinal axis is local Y, not the controller's local Z.
            result['assumed_barrel_diameter_m'] = 0.0146
            result['required_interface'] = 'barrel grasp and eight separate lip contacts'
            if size is not None:
                result['box_cross_section_minus_assumed_diameter_m'] = [
                    round(size[k] - 0.0146, 8) for k in (0, 2)]
                failures.append('no_cylindrical_barrel')
        result['interface_status'] = 'incompatible' if failures else 'requires_calibration_and_replay'
        report[oid] = result
    return report


def test_1_verify_9_cad_assets_and_hollow_pocket_seating() -> dict:
    """Verify all 9 small interactive CAD contracts load into MuJoCo 3.16 and the gold reference seats inside the hollow ESD tray pocket."""
    import mujoco
    loaded = {}
    for k in FTIR_9_INTERACTIVE_KINDS:
        art = load_labware_asset_contract(k)
        check_accessory_contract(k, art)
        loaded[k] = {
            'commercial_model': art.get('commercial_model'),
            'n_submeshes': len(art.get('submeshes', [])),
            'n_collision_boxes': len(art.get('collision_boxes_local', [])),
            'real_dimensions_m': art.get('real_dimensions_m'),
        }

    spec = build_ftir_flagship_spec()
    scene = build_lab_scene_ir(spec, bench_layout='standard', real_scale=True)
    emb = create_embodiment('legged_humanoid')
    xml, _ = compile_scene_to_mjcf(scene, emb)
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)

    check_compiled_accessories(m, spec, scene, loaded)
    tray_bid = m.body('obj_fix_sample_tray').id
    # Settle scene first
    for _ in range(40):
        mujoco.mj_step(m, d)
    tray_pos = d.xpos[tray_bid].copy()
    tray_rim_top_z = float(tray_pos[2] + 0.011)  # half of 0.022 m


    # Check multi-box colliders exist on sample_tray_box and sample_retaining_ring
    tray_cboxes = sum(1 for gi in range(m.ngeom) if int(m.geom_bodyid[gi]) == tray_bid and int(m.geom_contype[gi]) != 0)
    ring_bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, 'obj_fix_retaining_ring')
    ring_cboxes = sum(1 for gi in range(m.ngeom) if int(m.geom_bodyid[gi]) == ring_bid and int(m.geom_contype[gi]) != 0)
    assert tray_cboxes >= 5, f'Expected hollow multi-box colliders on sample_tray_box, got {tray_cboxes}'
    assert ring_cboxes >= 4, f'Expected hollow aperture colliders on sample_retaining_ring, got {ring_cboxes}'

    # Drop `spec_gold_ref` (45 mm OD) right into front-left pocket of tray (`-0.026, -0.026`)
    gold_jid = m.joint('fj_spec_gold_ref').id
    qadr = int(m.jnt_qposadr[gold_jid])
    d.qpos[qadr:qadr + 3] = [tray_pos[0] - 0.026, tray_pos[1] - 0.026, tray_rim_top_z + 0.022]
    d.qpos[qadr + 3:qadr + 7] = [1, 0, 0, 0]
    d.qvel[:] = 0.0
    mujoco.mj_forward(m, d)
    for _ in range(180):
        mujoco.mj_step(m, d)
    mujoco.mj_forward(m, d)
    tray = d.body('obj_fix_sample_tray')
    gold = d.geom('spec_gold_ref')
    rotation = tray.xmat.reshape(3, 3).T
    center = rotation @ (gold.xpos - tray.xpos)
    extent = np.abs(rotation @ gold.xmat.reshape(3, 3)) @ m.geom('spec_gold_ref').size
    boxes = load_labware_asset_contract('sample_tray_box')['collision_boxes_local']
    if boxes[0]['name'] != 'tray_floor_slab':
        raise ValueError('First tray collider must be the floor')
    pair = {m.geom('spec_gold_ref').id, m.geom('fix_sample_tray').id}
    force = np.zeros(6)
    floor_force = 0.0
    for i, contact in enumerate(d.contact):
        if {contact.geom1, contact.geom2} == pair:
            mujoco.mj_contactForce(m, d, i, force)
            floor_force += float(force[0])
    gap = check_pocket_seating(center, extent, boxes, floor_force)
    gold_bottom_z = float(gold.xpos[2] - np.abs(gold.xmat.reshape(3, 3)[2]) @ m.geom('spec_gold_ref').size)
    print(f'[PASS] 1/3 All 9/9 FTIR small interactive CAD contracts loaded (tray_cboxes={tray_cboxes}, ring_cboxes={ring_cboxes}) '
          f'& hollow pocket seating verified (gold_bottom={gold_bottom_z*1000:.1f}mm < rim={tray_rim_top_z*1000:.1f}mm)!')
    return {
        'loaded_9_assets': loaded,
        'stage_tool_contact_audit': tool_contact_audit(m),
        'floor_contact_n': floor_force,
        'tray_local_floor_gap_m': gap,
        'tray_cboxes': tray_cboxes,
        'ring_cboxes': ring_cboxes,
        'gold_bottom_z_m': round(gold_bottom_z, 4),
        'tray_rim_top_z_m': round(tray_rim_top_z, 4),
    }


def test_2_pure_passive_unactuated_door_contact_push_pull() -> dict:
    """Prove pure passive FTIR sliding door (actuator kp=0!) moves >= 4.5 cm with MuJoCo right-hand collider contact."""
    import mujoco
    spec = build_ftir_flagship_spec()
    scene = build_lab_scene_ir(spec, bench_layout='standard', real_scale=True)
    env = make_env(spec.paper_id, backend='mujoco', embodiment='legged_humanoid', deployment_mode='all_mobile', task_spec_override=(spec, scene))
    env.reset()
    b = env.backend
    # Turn OFF the FTIR door actuator (ZERO motor assistance!)
    aid_b = b._lid_act_map['dev_ftir']
    jid_b = b._lid_jnt_map['dev_ftir']
    lgid_b = b._lid_col_gid_map['dev_ftir']
    qadr_b = int(b.m.jnt_qposadr[jid_b])
    b.m.actuator_gainprm[aid_b, :] = 0.0
    b.m.actuator_biasprm[aid_b, :] = 0.0
    # Add light realistic slide-rail damping
    dadr_b = int(b.m.jnt_dofadr[jid_b])
    b.m.dof_damping[dadr_b] = 1.5
    mujoco.mj_forward(b.m, b.d)

    # Walk G1 right up to FTIR front & engage forward ergonomic torso lean so right Dex3-1 palm reaches past door mid-travel!
    door_pos0 = b.d.geom_xpos[lgid_b].copy()
    door_hy = float(b.m.geom_size[lgid_b][1])
    b._approach_base_for_target('mobile_0', (float(door_pos0[0]), float(door_pos0[1] + 0.12), float(door_pos0[2])), 'right')
    b._set_waist_lean('mobile_0', 0.36, steps=12)
    # Measure actual door collider front face in world coords after base approach + torso lean
    door_pos0 = b.d.geom_xpos[lgid_b].copy()
    door_hy = float(b.m.geom_size[lgid_b][1])
    # Select the actual right-hand collider sphere via MuJoCo geom name (100% unambiguous)
    r_hand_gids = [
        g for g in b._robots['mobile_0']['hand_col_geom_ids']
        if 'r_hand' in (mujoco.mj_id2name(b.m, mujoco.mjtObj.mjOBJ_GEOM, g) or '')
    ]
    if not r_hand_gids:
        raise ValueError('No right-hand collider')
    hand_gid = min(r_hand_gids)
    b._drive_arm_to_xyz('right', (float(door_pos0[0]), float(door_pos0[1] - door_hy - 0.06), float(door_pos0[2] + 0.09)), 0.25, robot_id='mobile_0', collision_free=True, orient_mode='position')
    r_info = b._robots['mobile_0']['arms']['right']
    ee_ref = b.d.site_xpos[r_info['site_id']].copy()
    hc_ref = b.d.geom_xpos[hand_gid].copy()
    ee_minus_hc = ee_ref - hc_ref
    # Target the right-hand collider sphere center right at the -Y front edge of `lid_col_dev_ftir`, then sweep +13 cm along +Y!
    hc_start = np.array([float(door_pos0[0]), float(door_pos0[1] - door_hy - 0.035), float(door_pos0[2])], dtype=float)
    hc_end = np.array([float(door_pos0[0]), float(door_pos0[1] - door_hy + 0.130), float(door_pos0[2])], dtype=float)
    push_start = tuple((hc_start + ee_minus_hc).tolist())

    b._drive_arm_segment('mobile_0', 'right', push_start, 0.22, tight_hand_margin=True, orient_mode='position', ignore_hand_obs_gid=lgid_b)

    q0 = float(b.d.qpos[qadr_b])
    peak_force_n = 0.0
    contact_steps = 0
    f_buf = np.zeros(6, dtype=float)
    # Temporarily remove door from IK avoidance set so G1 intentionally pushes THROUGH the door's initial plane!
    b._obstacle_geom_ids.discard(lgid_b)
    try:
        for k in range(1, 41):
            u = k / 40.0
            hc_tgt = hc_start + u * (hc_end - hc_start)
            ee_minus_hc_live = b.d.site_xpos[r_info['site_id']].copy() - b.d.geom_xpos[hand_gid].copy()
            tgt = hc_tgt + ee_minus_hc_live
            q_des = b._solve_arm_ik('right', tgt, robot_id='mobile_0', orient_mode='position')
            for aid_arm, val in zip(r_info['act_ids'], q_des):
                b.d.ctrl[aid_arm] = float(val)
            for _ in range(12):
                mujoco.mj_step(b.m, b.d)
                contacts = []
                for ci, c in enumerate(b.d.contact):
                    if lgid_b in (c.geom1, c.geom2):
                        mujoco.mj_contactForce(b.m, b.d, ci, f_buf)
                        contacts.append((c.geom1, c.geom2, float(f_buf[0])))
                fn = hand_push_force(contacts, lgid_b, r_hand_gids)
                if fn > 0.05:
                    contact_steps += 1
                    peak_force_n = max(peak_force_n, fn)
    finally:
        b._obstacle_geom_ids.add(lgid_b)
    q_open = float(b.d.qpos[qadr_b])
    disp_open_cm = (q_open - q0) * 100.0
    hc_final = b.d.geom_xpos[hand_gid].copy()
    door_final = b.d.geom_xpos[lgid_b].copy()
    env.close()

    assert disp_open_cm >= 4.5 and peak_force_n >= 0.5 and contact_steps >= 5, (
        f'Passive unactuated door contact push failed: disp={disp_open_cm:.2f}cm, peak_F={peak_force_n:.2f}N, '
        f'contact_steps={contact_steps}, door0={np.round(door_pos0,3)}, door1={np.round(door_final,3)}, hc1={np.round(hc_final,3)}'
    )
    print(f'[PASS] 2/3 PURE PASSIVE unactuated FTIR door (kp=0) slid open {disp_open_cm:.2f} cm with G1 right-hand '
          f'contact force (peak={peak_force_n:.1f} N over {contact_steps} contact steps)!')
    return {
        'actuator_kp': 0.0,
        'q_closed_m': round(q0, 4),
        'q_opened_m': round(q_open, 4),
        'passive_displacement_cm': round(disp_open_cm, 2),
        'peak_contact_force_n': round(peak_force_n, 2),
        'contact_steps': contact_steps,
    }


def test_3_full_g1_dex3_closed_loop_and_hd_video(out_dir: Path) -> dict:
    """Run the three-operation spectral fixture, negative controls and dual-view video."""
    import mujoco
    import shutil
    import subprocess
    from PIL import Image, ImageDraw, ImageFont

    out_dir.mkdir(parents=True, exist_ok=True)
    spec_ok = build_ftir_flagship_spec(bind_white_peak_cm1=1623.0)
    scene_ok = build_lab_scene_ir(spec_ok, bench_layout='standard', real_scale=True)

    # Verify exact 1:1 commercial scale
    ftir_dev = next(d for d in scene_ok.devices if d.device_id == 'dev_ftir')
    assert ftir_dev.scale_factors_xyz == (1.0, 1.0, 1.0), f'Not 1:1 scale: {ftir_dev.scale_factors_xyz}'

    env = make_env(
        spec_ok.paper_id,
        backend='mujoco',
        embodiment='legged_humanoid',
        deployment_mode='all_mobile',
        task_spec_override=(spec_ok, scene_ok),
    )
    env.reset()
    b = env.backend

    # Dual-camera EGL renderer (side-by-side overview + close-up FTIR & bench view)
    ren = mujoco.Renderer(b.m, height=540, width=720)
    cam_ov = mujoco.MjvCamera()
    cam_ov.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam_ov.lookat[:] = [0.0, 0.35, 0.92]
    cam_ov.distance = 2.65
    cam_ov.azimuth = 112.0
    cam_ov.elevation = -24.0

    cam_cu = mujoco.MjvCamera()
    cam_cu.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam_cu.lookat[:] = [ftir_dev.position_m[0], ftir_dev.position_m[1] - 0.05, ftir_dev.position_m[2] + 0.06]
    cam_cu.distance = 0.98
    cam_cu.azimuth = 128.0
    cam_cu.elevation = -22.0

    cam_prep = mujoco.MjvCamera()
    cam_prep.type = mujoco.mjtCamera.mjCAMERA_FREE
    prep_bench = next(bn for bn in scene_ok.benches if bn.bench_id == 'ws_prep')
    cam_prep.lookat[:] = [prep_bench.position_m[0], prep_bench.position_m[1], prep_bench.position_m[2] + prep_bench.size_m[2] * 0.5 + 0.03]
    cam_prep.distance = 0.85
    cam_prep.azimuth = 105.0
    cam_prep.elevation = -38.0

    try:
        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 20)
    except Exception:
        font = ImageFont.load_default()

    frames: list[np.ndarray] = []
    keyframes: list[tuple[str, Image.Image]] = []
    step_counter = [0]

    def _capture(label: str | None = None, *, use_prep_cam: bool = False) -> None:
        ren.update_scene(b.d, camera=cam_ov)
        rgb_ov = ren.render()
        ren.update_scene(b.d, camera=(cam_prep if use_prep_cam else cam_cu))
        rgb_cu = ren.render()
        panel = np.concatenate([rgb_ov, rgb_cu], axis=1)
        im = Image.fromarray(panel)
        if label:
            dr = ImageDraw.Draw(im)
            dr.rectangle([(0, 0), (1440, 38)], fill=(18, 26, 36))
            dr.text((14, 8), label, fill=(238, 244, 250), font=font)
            keyframes.append((label, im.copy()))
        frames.append(np.asarray(im, dtype=np.uint8))

    # Hook _sim_step to sample smooth HD dual-view video frames every 110 physics ticks (~200 frames in ~4 min!)
    orig_sim_step = b._sim_step
    def _hooked_sim_step(*a, **kw):
        orig_sim_step(*a, **kw)
        step_counter[0] += 1
        if step_counter[0] % 110 == 0:
            _capture()
    b._sim_step = _hooked_sim_step

    _capture('01. Simulation: G1 29DoF + Dual Dex3 | Accessory Component Fixture', use_prep_cam=True)

    t0 = time.time()
    for op in spec_ok.operations:
        for st in op.skills:
            res = env.step({'skill': st.skill, 'args': st.args})[4]['step_result']
            assert res['ok'], f'G1+Dex3 FTIR Flagship step failed: {op.op_id}/{st} -> {res}'
            if st.skill == 'pick' and st.args.get('object_id') == 'spec_gold_ref':
                _capture('02. G1 Dex3-1 Grasping Infragold Calibration Standard (<=35mm Contact)', use_prep_cam=True)
            elif st.skill == 'open' and op.op_id == 'op_01_gold_background':
                _capture('03. G1 Dex3-1 Sliding Nicolet 6700 Chamber Door Open')
            elif st.skill == 'mount' and st.args.get('object_id') == 'spec_gold_ref':
                _capture('04. Infragold Seated in PIKE IntegratIR Optical Port (Simulated Gravity)')
            elif st.skill == 'press_button' and st.args.get('button') == 'BACKGROUND':
                _capture('05. G1 Dex3-1 Physically Pressing FTIR BACKGROUND Button (<=8mm)')
            elif st.skill == 'press_button' and st.args.get('button') == 'SAMPLE' and op.op_id == 'op_02_white_witness_ftir':
                _capture('06. G1 Dex3-1 Acquiring White Witness Spectrum (1623 cm-1 Verified)')
        rc = env.step({'skill': 'complete_op', 'args': {'op_id': op.op_id}})[4]['step_result']
        assert rc['ok'], f'complete_op failed: {op.op_id} -> {rc}'

    rep_ok = env.verify(require_dynamic_contact=True)
    wall_s = round(time.time() - t0, 2)
    ren.close()
    env.close()

    assert rep_ok.passed and rep_ok.dynamic_contact_verified and rep_ok.checks.get('scientific_targets_verified') is True, (
        f'G1+Dex3 FTIR Flagship FAILED: checks={rep_ok.checks} audit={rep_ok.runtime_physics_audit} targets={rep_ok.scientific_target_results}'
    )

    # Save HD dual-view MP4 (H.264 via imageio or ffmpeg) + 6-panel keyframe contact sheet (PIL)
    mp4_path = out_dir / 'ftir_flagship_g1_dex3_dualview.mp4'
    wrote_mp4 = False
    try:
        import imageio.v2 as imageio
        with imageio.get_writer(str(mp4_path), fps=16, codec='libx264', quality=7, macro_block_size=1) as w:
            for fr in frames:
                w.append_data(fr)
        wrote_mp4 = mp4_path.exists() and mp4_path.stat().st_size > 1024
    except Exception:
        wrote_mp4 = False
    if not wrote_mp4 and shutil.which('ffmpeg'):
        proc = subprocess.Popen(
            [
                'ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',
                '-s', '1440x540', '-pix_fmt', 'rgb24', '-r', '16', '-i', '-',
                '-an', '-vcodec', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '22', str(mp4_path),
            ],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        assert proc.stdin is not None
        for fr in frames:
            proc.stdin.write(fr.tobytes())
        proc.stdin.close()
        proc.wait(timeout=120)
        wrote_mp4 = mp4_path.exists() and mp4_path.stat().st_size > 1024
    assert wrote_mp4, f'Failed to write HD dual-view MP4 at {mp4_path}'

    sheet_path = out_dir / 'ftir_flagship_g1_dex3_keyframes.png'
    kf_imgs = [im.resize((960, 360), Image.Resampling.LANCZOS) for _, im in keyframes[:6]]
    while len(kf_imgs) < 6:
        kf_imgs.append(kf_imgs[-1])
    grid = Image.new('RGB', (1920, 1080), (16, 20, 26))
    for idx_k, kim in enumerate(kf_imgs):
        gx = (idx_k % 2) * 960
        gy = (idx_k // 2) * 360
        grid.paste(kim, (gx, gy))
    grid.save(str(sheet_path))

    # Negative control 1: Wrong target (unbind 1623 cm-1 -> falls back to 1085 cm-1 -> MUST FAIL!)
    spec_bad = build_ftir_flagship_spec(bind_white_peak_cm1=None)
    scene_bad = build_lab_scene_ir(spec_bad, bench_layout='standard', real_scale=True)
    env_bad = make_env(spec_bad.paper_id, backend='mujoco', embodiment='legged_humanoid', deployment_mode='all_mobile', task_spec_override=(spec_bad, scene_bad))
    env_bad.reset()
    for op in spec_bad.operations:
        for st in op.skills:
            r_b = env_bad.step({'skill': st.skill, 'args': st.args})[4]['step_result']
            assert r_b['ok'], f'Wrong-target neg control step failed unexpectedly: {st} -> {r_b}'
        env_bad.step({'skill': 'complete_op', 'args': {'op_id': op.op_id}})
    rep_bad = env_bad.verify(require_dynamic_contact=True)
    env_bad.close()
    assert rep_bad.checks['all_branch_operations_completed'] is True
    assert rep_bad.checks['scientific_targets_verified'] is False
    assert rep_bad.passed is False, 'Wrong-target negative control MUST be rejected!'

    print(
        f"[PASS] G1 + dual Dex3 spectral component controls passed "
        f"(cols={rep_ok.runtime_physics_audit['robot_env_collision_count']}, "
        f"raw_pen={rep_ok.runtime_physics_audit['raw_max_robot_penetration_m']*1000:.2f}mm, "
        f"grasp={rep_ok.runtime_physics_audit['max_grasp_contact_gap_m']*1000:.1f}mm, "
        f"lid={rep_ok.runtime_physics_audit['max_lid_contact_gap_m']*1000:.1f}mm, "
        f"tp={rep_ok.runtime_physics_audit['object_teleport_count']}, wall={wall_s}s, frames={len(frames)}) "
        f"& wrong-target 1085 cm-1 REJECTED!"
    )
    return {
        'passed': True,
        'embodiment': 'legged_humanoid (Unitree G1 29-DoF + Dual Dex3-1)',
        'scales_all_1to1': True,
        'runtime_physics_audit': rep_ok.runtime_physics_audit,
        'scientific_target_results': rep_ok.scientific_target_results,
        'wrong_target_rejected': True,
        'wall_s': wall_s,
        'video_frames': len(frames),
        'mp4_path': str(mp4_path),
        'keyframe_sheet_path': str(sheet_path),
    }


SEGMENTS = ['1-4', '5-6', '7-8', '9a', '9b', '10', '11-12']
REFERENCE_CHECKS = """
01_grasp_and_lift 02_declared_route 02_coarse_waypoints 02_settled 02_loaded_route
02_precise_arrival 03_sample_lift 04_flip_hover 05_supported_release 06_retained_lift
06_return_to_tray 07_reference_setup 08_background 09a_return_gold 09b_transfer
10_sample 11_unload 12_close_exit
""".split()
TASK_CHECKS = """
continuous_native_history safe_handling linked_measurement reference_in_cap pen_released_on_rest
tweezers_released_on_tray unloaded_face_up reopened_and_closed withdrawn initial_supports console_complete
""".split()


def _sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _require_checks(section, names):
    checks = section['checks']
    failed = [name for name in names if checks.get(name) is not True]
    if failed or any(value is not True for value in checks.values()):
        raise ValueError(f'Missing or failed replay checks: {failed or checks}')


def _array_header(archive, name):
    """Inspect native recorder dimensions without loading the full control stream."""
    entry = archive.getinfo(name + '.npy')
    with archive.open(entry) as stream:
        if np.lib.format.read_magic(stream) != (1, 0):
            raise ValueError(f'Unexpected native array format: {name}')
        shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
        if len(shape) != 1 or not shape[0] or stream.tell() + shape[0] * dtype.itemsize != entry.file_size:
            raise ValueError(f'Empty or truncated native record: {name}')
        return shape[0], dtype


def _reference_run(root, result, row):
    """Bind the independent replay to its recorder inputs without stepping a second time."""
    physical = result['physical']
    task, measurement = physical['task_outcome'], physical['measurement_component']
    reference = physical['reference_demo']
    if not (result['native_replay_exact'] is True and reference['evaluated'] is True
            and reference['passed'] is True and reference['failed_checks'] == []
            and physical['complete_demo_qualified'] is True and physical['missing_physical_inputs'] == []
            and physical['measured_actions_passed'] is True and physical['independent_executions_required'] == 2):
        raise ValueError('Missing or unsuccessful independent reference-demo replay')
    _require_checks(physical, REFERENCE_CHECKS)
    _require_checks(task, TASK_CHECKS)
    _require_checks(measurement, ('reference', 'witness', 'configuration', 'linked_acquisition'))
    if not (task['passed'] is True and task['incomplete'] is False and task['failure'] is None
            and measurement['passed'] is True):
        raise ValueError('Missing or failed physical task or acquisition')
    background, sample = measurement['background'], measurement['sample']
    if not (background['object_id'] == 'pike_reference' and sample['object_id'] == 'optical_witness_white'
            and background['physical_procedure_valid'] is True and sample['physical_procedure_valid'] is True
            and sample['qualified_background_sequence'] == background['sequence']
            and background['configuration_id'] and background['configuration_id'] == sample['configuration_id']
            and background['started_s'] < background['finished_s'] <= sample['started_s'] < sample['finished_s']):
        raise ValueError('Unlinked or invalid measurement receipts')

    archive = root / 'native_chain.zip'
    with ZipFile(archive) as z:
        meta = json.loads(z.read('metadata.json'))
        if 'episode_budget_steps' in meta or meta['dt'] != 1.25e-5 or meta['mujoco'] != '3.16.0':
            raise ValueError('Expected the reference recorder and 12.5 microsecond native clock')
        if not all(meta.get(key) for key in ('initial','terminal','mjb_sha256','navigation','active_key','planned_crouch_m')):
            raise ValueError('Missing integration, model or reference event records')
        if not 0 < meta['blocks'] <= len(z.infolist()) or not z.getinfo('plant.mjb').file_size:
            raise ValueError('Missing control stream')
        initial = _array_header(z, 'before_forward')
        if initial != _array_header(z, 'initial_integration') or initial[1] != np.dtype('<f8'):
            raise ValueError('Inconsistent integration state records')
        controls = 0
        for i in range(meta['blocks']):
            length, dtype = _array_header(z, f'controls_{i}')
            if dtype != np.dtype([('step', '<u8'), ('ctrl', '<f8', (44,))]):
                raise ValueError('Expected 43 motors plus native suction')
            controls += length
    steps = meta['steps']
    if not (steps > 0 and steps == result['steps'] == result['device_updates'] == task['native_steps']
            and controls == result['control_rows'] <= steps and result['terminal'] == meta['terminal']
            and result['source_sha256'] == _sha256(archive)
            and result['contract_sha256'] == meta['contract_sha256'] == _sha256(root/'contract.json')
            and result['world_sha256'] == meta['world_sha256'] == _sha256(root/'world.xml')):
        raise ValueError('Replay and native recording disagree')
    segments = []
    previous = -1
    for entry in meta['phases']:
        step = entry['step']
        if not previous < step < steps or (previous == -1 and step != 0) or not entry['digest']:
            raise ValueError('Incomplete or inconsistent recorded phase boundaries')
        if not segments or segments[-1] != entry['segment']:
            segments.append(entry['segment'])
        previous = step
    if segments != SEGMENTS or result['segments'] != segments:
        raise ValueError('Missing stages or discontinuous replay')
    launch = json.loads((root.parent/'run_meta.json').read_bytes())
    # Provenance for de-duplication. Deterministic repetitions may have identical state digests.
    identity = (launch['started_epoch'], int(launch['timeout_pid']), int(launch['timeout_start']))
    if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in identity):
        raise ValueError('Incomplete launch provenance')
    row.update(steps=steps, archive_sha256=result['source_sha256'], launch=identity)
    return identity


def continuous_runs(pairs):
    launches, reports, rows = set(), set(), []
    for root, replay in pairs:
        row = dict(root=str(root), replay=str(replay), reference_run_verified=False)
        rows.append(row)
        try:
            result = json.loads(replay.read_bytes())
            physical = result['physical']
            for name in ('task_outcome', 'measurement_component', 'reference_demo'):
                row[name] = physical.get(name)
            identity = _reference_run(root, result, row)
            if identity in launches or replay.resolve() in reports:
                raise ValueError('Repeated launch provenance or replay report')
            launches.add(identity)
            reports.add(replay.resolve())
            row['reference_run_verified'] = True
        except (OSError, BadZipFile, EOFError, ValueError, KeyError, TypeError, AttributeError) as exc:
            row['rejection'] = str(exc)
    return dict(scope='Paper 1 continuous reference demonstration', runs=rows,
                verified_executions=len(launches), continuous_12_stage_verified=len(launches) >= 2)


def main() -> None:
    if not __debug__:
        raise RuntimeError('Certification requires assertions enabled')
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--continuous-run', type=Path, nargs=2, action='append', metavar=('LIVE', 'REPLAY_JSON'),
                      help='Check a reference recording and native replay. Supply twice for full acceptance.')
    mode.add_argument('--check-tool-contact', action='store_true',
                    help='Only compile MJCF and check 12-stage interface requirements. Exit 1 for known incompatibilities.')
    ap.add_argument('--out-dir', default='/tmp/ftir_flagship_g1_dex3')
    args = ap.parse_args()
    if args.continuous_run:
        report = continuous_runs(args.continuous_run)
        print(json.dumps(report, indent=2))
        if not report['continuous_12_stage_verified']:
            raise SystemExit(1)
        return
    if args.check_tool_contact:
        import mujoco
        spec = build_ftir_flagship_spec()
        scene = build_lab_scene_ir(spec, bench_layout='standard', real_scale=True)
        xml, _ = compile_scene_to_mjcf(scene, create_embodiment('legged_humanoid'))
        audit = tool_contact_audit(mujoco.MjModel.from_xml_string(xml))
        print(json.dumps(audit, indent=2))
        if any(a['incompatibilities'] for a in audit.values()):
            raise SystemExit(1)
        return
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    r1 = test_1_verify_9_cad_assets_and_hollow_pocket_seating()
    r2 = test_2_pure_passive_unactuated_door_contact_push_pull()
    r3 = test_3_full_g1_dex3_closed_loop_and_hd_video(out_dir)

    report = {
        'schema': 'sciencegym.ftir_flagship_g1_dex3_cert.v2',
        'scope': 'accessory seating, passive push and synthetic spectral controls',
        'continuous_12_stage_verified': False,
        'test_1_cad_and_hollow_pocket': r1,
        'test_2_pure_passive_door_contact': r2,
        'test_3_g1_dex3_closed_loop': r3,
    }
    rep_path = out_dir / 'ftir_flagship_g1_dex3_cert.json'
    rep_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for tool, evidence in r1['stage_tool_contact_audit'].items():
        print(f"12-stage contact interface {tool}: {evidence['interface_status']}")
    print(f'\nPhase 2 component checks passed (3/3). Continuous 12-stage run unverified. Report -> {rep_path}')


if __name__ == '__main__':
    main()
