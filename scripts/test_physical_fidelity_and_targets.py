#!/usr/bin/env python3
"""Adversarial test suite for 1:1 real scale, moving door colliders, physical button contact,
labware-port geometric compatibility, balance tare/display linkage, and paper-bound scientific targets."""
from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sciencegym.assets.articulated_contract import load_articulated_instrument
from sciencegym.assets.labware_catalog import get_labware_spec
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
)


def _make_ftir_target_spec(
    *,
    bind_peak_cm1: float | None = 1623.0,
    include_nmr_and_centrifuge: bool = True,
) -> PaperTaskSpec:
    dev_types = {'dev_ftir': 'ftir_spectrometer', 'dev_bal': 'analytical_balance'}
    dev_stations = {'dev_ftir': 'ws_ftir', 'dev_bal': 'ws_prep'}
    stations = ['ws_prep', 'ws_ftir']
    if include_nmr_and_centrifuge:
        dev_types['dev_nmr'] = 'nmr_spectrometer'
        dev_types['dev_cent'] = 'centrifuge'
        dev_stations['dev_nmr'] = 'ws_nmr'
        dev_stations['dev_cent'] = 'ws_prep'
        stations.append('ws_nmr')

    film_props = {'peak_wavenumber_cm1': bind_peak_cm1} if bind_peak_cm1 is not None else {}
    specs = [
        SpecimenSpec(
            specimen_id='spec_gold_ref',
            name='Gold Background Mirror Standard',
            kind='gold_reference',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('gold_reference').default_size_m,
            is_reference=True,
        ),
        SpecimenSpec(
            specimen_id='spec_target_film',
            name='Perovskite C=O Passivated Film Coupon',
            kind='coupon_plate',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('coupon_plate').default_size_m,
            scientific_properties=film_props,
        ),
        SpecimenSpec(
            specimen_id='spec_nmr_tube',
            name='5 mm NMR Sample Tube',
            kind='nmr_tube',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('nmr_tube').default_size_m,
        ),
        SpecimenSpec(
            specimen_id='spec_conical_26mm',
            name='15 mL Conical Vial (26 mm OD)',
            kind='conical_vial',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('conical_vial').default_size_m,
        ),
        SpecimenSpec(
            specimen_id='spec_microtube',
            name='1.5 mL Eppendorf Microtube (11 mm OD)',
            kind='microtube_1_5ml',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('microtube_1_5ml').default_size_m,
            scientific_properties={'solid_mass_mg': 150.0},
        ),
        SpecimenSpec(
            specimen_id='spec_plate96',
            name='96-Well Assay Microplate',
            kind='microplate_96',
            initial_station_id='ws_prep',
            size_m=get_labware_spec('microplate_96').default_size_m,
        ),
    ]
    op_bg = OperationSpec(
        op_id='op_bg',
        title='FTIR Background Reference',
        category='calibration_reference',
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
            SkillStep('press_button', {'device_id': 'dev_ftir', 'button': 'BACKGROUND'}),
            SkillStep('wait_process', {'device_id': 'dev_ftir', 'duration_s': 1.0}),
            SkillStep('open', {'device_id': 'dev_ftir'}),
            SkillStep('unmount', {'object_id': 'spec_gold_ref', 'device_id': 'dev_ftir'}),
            SkillStep('close', {'device_id': 'dev_ftir'}),
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('place', {'object_id': 'spec_gold_ref', 'station_id': 'ws_prep'}),
        ],
    )
    op_meas = OperationSpec(
        op_id='op_ftir_1623',
        title='Verify C=O Carbonyl Peak at 1623 cm-1',
        category='characterization',
        station_id='ws_ftir',
        device_id='dev_ftir',
        specimen_ids=['spec_target_film'],
        requires_ops=['op_bg'],
        requires_background_of=['dev_ftir'],
        skills=[
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('pick', {'object_id': 'spec_target_film'}),
            SkillStep('navigate', {'station_id': 'ws_ftir'}),
            SkillStep('open', {'device_id': 'dev_ftir'}),
            SkillStep('mount', {'object_id': 'spec_target_film', 'device_id': 'dev_ftir'}),
            SkillStep('close', {'device_id': 'dev_ftir'}),
            SkillStep('press_button', {'device_id': 'dev_ftir', 'button': 'SAMPLE'}),
            SkillStep('wait_process', {'device_id': 'dev_ftir', 'duration_s': 1.0}),
            SkillStep('read_instrument', {'device_id': 'dev_ftir'}),
            SkillStep('open', {'device_id': 'dev_ftir'}),
            SkillStep('unmount', {'object_id': 'spec_target_film', 'device_id': 'dev_ftir'}),
            SkillStep('close', {'device_id': 'dev_ftir'}),
            SkillStep('navigate', {'station_id': 'ws_prep'}),
            SkillStep('place', {'object_id': 'spec_target_film', 'station_id': 'ws_prep'}),
        ],
    )
    return PaperTaskSpec(
        paper_id='test_cns_v2_ftir_1623',
        title='Synthetic Adversarial Fidelity & Scientific Target Test',
        doi='10.1038/test',
        domain='materials_energy',
        scope='cns_v2_fulltext_si',
        source_folder='test',
        stations=stations,
        device_types=dev_types,
        device_stations=dev_stations,
        specimens=specs,
        tools=[],
        operations=[op_bg, op_meas],
        branches=[BranchSpec('FULL', 'Full', ['op_bg', 'op_ftir_1623'], required_controls=['reference'])],
        contract=ContractSpec(
            required_operation_ids=['op_bg', 'op_ftir_1623'],
            required_controls=['reference'],
            scientific_targets=[
                {
                    'target_id': 'ftir_carbonyl_1623',
                    'device_id': 'dev_ftir',
                    'specimen_id': 'spec_target_film',
                    'metric': 'peak_wavenumber_cm1',
                    'expected': 1623.0,
                    'tolerance': 15.0,
                }
            ],
        ),
        metadata={'real_scale': True, 'strict_v2_physics': True},
    )


def test_1_real_1to1_commercial_scale_and_door_colliders() -> None:
    spec = _make_ftir_target_spec()
    scene = build_lab_scene_ir(spec, bench_layout='standard', real_scale=True)
    dmap = scene.device_map()
    for did, dtype in spec.device_types.items():
        art = load_articulated_instrument(dtype)
        assert art is not None, f'Expected articulated manifest for {dtype}'
        rdim = art['real_dimensions_m']
        dev = dmap[did]
        assert dev.scale_factors_xyz == (1.0, 1.0, 1.0), f'{did} not 1:1 scale: {dev.scale_factors_xyz}'
        for axis in range(3):
            assert abs(dev.size_m[axis] - float(rdim[axis])) < 1e-4, f'{did} axis {axis} mismatch: {dev.size_m} vs {rdim}'

    # Verify compiled MJCF emits REAL moving door collision boxes (contype=4 conaffinity=3) inside lid_body_*!
    emb = create_embodiment('wheeled_humanoid')
    mjcf_xml, meta = compile_scene_to_mjcf(scene, emb)
    obstacle_geoms = meta['obstacle_geoms']
    for did in ('dev_ftir', 'dev_bal', 'dev_nmr', 'dev_cent'):
        col_name = f'lid_col_{did}'
        assert col_name in obstacle_geoms, f'Missing moving door collider {col_name} in obstacle_geoms'
        assert f'name="{col_name}"' in mjcf_xml and 'contype="4" conaffinity="3"' in mjcf_xml
    print('[PASS] 1/6 Exact 1:1 commercial scale (scale_xyz=1.0) & moving door collision boxes verified')


def _do(env, skill: str, args: dict) -> dict:
    return env.step({'skill': skill, 'args': args})[4]['step_result']


def test_2_button_contact_negative_controls() -> None:
    spec = _make_ftir_target_spec()
    scene = build_lab_scene_ir(spec, real_scale=True)
    env = make_env(spec.paper_id, backend='kinematic', task_spec_override=(spec, scene), strict_physical_buttons=True)
    env.reset()

    # 2a. Missing button coordinate MUST fail loudly (NO silent fallback to button #0!)
    res_missing = _do(env, 'press_button', {'device_id': 'dev_ftir', 'button': 'NONEXISTENT_BTN'})
    assert not res_missing['ok'] and 'missing_button_coordinate' in res_missing['error'], f'Unexpected: {res_missing}'

    dev = scene.device_map()['dev_ftir']
    art = load_articulated_instrument('ftir_spectrometer')
    bg_xyz, bg_n = env._physical_button_surface(dev, art, 'BACKGROUND')
    smp_xyz, smp_n = env._physical_button_surface(dev, art, 'SAMPLE')

    # 2b. Hover-only 15 mm outward along panel normal without pressing -> REJECTED!
    ev_hover = env.evaluate_button_contact(
        'dev_ftir', 'BACKGROUND',
        (bg_xyz[0] + bg_n[0] * 0.015, bg_xyz[1] + bg_n[1] * 0.015, bg_xyz[2] + bg_n[2] * 0.015),
    )
    assert not ev_hover['ok'] and 'hover_without_contact' in ev_hover['reason'], f'Hover not caught: {ev_hover}'

    # 2c. Wrong button pressed (EE on SAMPLE while expecting BACKGROUND) -> REJECTED!
    ev_wrong = env.evaluate_button_contact(
        'dev_ftir', 'BACKGROUND',
        (smp_xyz[0] + smp_n[0] * 0.002, smp_xyz[1] + smp_n[1] * 0.002, smp_xyz[2] + smp_n[2] * 0.002),
    )
    assert not ev_wrong['ok'] and 'wrong_button_pressed' in ev_wrong['reason'], f'Wrong button not caught: {ev_wrong}'

    # 2d. Adjacent button graze midpoint -> REJECTED!
    ev_adj = env.evaluate_button_contact(
        'dev_ftir', 'BACKGROUND',
        (0.5 * (bg_xyz[0] + smp_xyz[0]) - 0.001, bg_xyz[1], bg_xyz[2] + bg_n[2] * 0.002),
    )
    assert not ev_adj['ok'], f'Adjacent button graze erroneously accepted: {ev_adj}'

    # 2e. Direct contact plunge on BACKGROUND -> ACCEPTED!
    ev_ok = env.evaluate_button_contact(
        'dev_ftir', 'BACKGROUND',
        (bg_xyz[0] + bg_n[0] * 0.002, bg_xyz[1] + bg_n[1] * 0.002, bg_xyz[2] + bg_n[2] * 0.002),
    )
    assert ev_ok['ok'], f'Valid contact failed: {ev_ok}'

    # 2f. Also verify front-panel vertical button (-Y normal) hover rejection on analytical_balance TARE!
    dev_bal = scene.device_map()['dev_bal']
    art_bal = load_articulated_instrument('analytical_balance')
    tare_xyz, tare_n = env._physical_button_surface(dev_bal, art_bal, 'TARE')
    assert tare_n == (0.0, -1.0, 0.0)
    ev_bal_hover = env.evaluate_button_contact('dev_bal', 'TARE', (tare_xyz[0], tare_xyz[1] - 0.015, tare_xyz[2]))
    assert not ev_bal_hover['ok'] and 'hover_without_contact' in ev_bal_hover['reason']
    env.close()
    print('[PASS] 2/6 Physical button negative controls (missing coord, hover-only, wrong key, valid contact) verified')


def test_3_labware_port_geometry_compatibility() -> None:
    spec = _make_ftir_target_spec()
    scene = build_lab_scene_ir(spec, real_scale=True)
    env = make_env(spec.paper_id, backend='kinematic', task_spec_override=(spec, scene), strict_labware_geometry=True)
    env.reset()

    # 3a. 26 mm conical vial into 5.5 mm NMR bore -> REJECTED!
    _do(env, 'navigate', {'station_id': 'ws_prep'})
    _do(env, 'pick', {'object_id': 'spec_conical_26mm'})
    _do(env, 'navigate', {'station_id': 'ws_nmr'})
    _do(env, 'open', {'device_id': 'dev_nmr'})
    r_bad_nmr = _do(env, 'mount', {'object_id': 'spec_conical_26mm', 'device_id': 'dev_nmr'})
    assert not r_bad_nmr['ok'] and 'labware_kind_incompatible' in r_bad_nmr['error'], f'26mm vial not blocked in NMR: {r_bad_nmr}'

    # 3b. 5 mm NMR tube into NMR bore -> ACCEPTED!
    _do(env, 'navigate', {'station_id': 'ws_prep'})
    _do(env, 'place', {'object_id': 'spec_conical_26mm', 'station_id': 'ws_prep'})
    _do(env, 'pick', {'object_id': 'spec_nmr_tube'})
    _do(env, 'navigate', {'station_id': 'ws_nmr'})
    r_ok_nmr = _do(env, 'mount', {'object_id': 'spec_nmr_tube', 'device_id': 'dev_nmr'})
    assert r_ok_nmr['ok'], f'5mm NMR tube failed: {r_ok_nmr}'

    # 3c. 96-well microplate into Eppendorf 5425R microcentrifuge -> REJECTED!
    _do(env, 'navigate', {'station_id': 'ws_prep'})
    _do(env, 'pick', {'object_id': 'spec_plate96'})
    _do(env, 'open', {'device_id': 'dev_cent'})
    r_bad_cent = _do(env, 'mount', {'object_id': 'spec_plate96', 'device_id': 'dev_cent'})
    assert not r_bad_cent['ok'] and 'labware_kind_incompatible' in r_bad_cent['error'], f'Plate96 not blocked in centrifuge: {r_bad_cent}'
    env.close()
    print('[PASS] 3/6 Labware-to-port geometric compatibility (5mm NMR tube & centrifuge rotor) verified')


def test_4_analytical_balance_mass_tare_display_linkage() -> None:
    spec = _make_ftir_target_spec()
    scene = build_lab_scene_ir(spec, real_scale=True)
    env = make_env(spec.paper_id, backend='kinematic', task_spec_override=(spec, scene), strict_physical_buttons=False)
    env.reset()

    _do(env, 'navigate', {'station_id': 'ws_prep'})
    _do(env, 'pick', {'object_id': 'spec_microtube'})
    _do(env, 'open', {'device_id': 'dev_bal'})
    _do(env, 'mount', {'object_id': 'spec_microtube', 'device_id': 'dev_bal'})
    _do(env, 'close', {'device_id': 'dev_bal'})
    # Microtube has 150 mg solid + 500 uL default liquid = 650 mg gross -> display shows 650 mg!
    obs1 = env.devices['dev_bal'].public_observation()
    assert abs(obs1['display_mass_mg'] - 650.0) < 1.0, f'Expected ~650 mg display, got {obs1}'

    # Press TARE -> display zeroes cleanly!
    _do(env, 'press_button', {'device_id': 'dev_bal', 'button': 'TARE'})
    obs2 = env.devices['dev_bal'].public_observation()
    assert obs2['display_mass_mg'] == 0.0 and abs(obs2['tare_offset_mg'] - 650.0) < 1.0, f'Tare failed: {obs2}'

    # Add 85 uL sample liquid -> net mass reading ~ 85 mg (NOT hardcoded 250 mg!)
    env.sample_dynamics.specimens['spec_microtube'].volume_ul += 85.0
    r_acq = _do(env, 'press_button', {'device_id': 'dev_bal', 'button': 'ACQUIRE'})
    assert r_acq['ok'] and abs(r_acq['reading']['mass_mg'] - 85.0) < 3.0, f'Expected ~85 mg net reading, got {r_acq}'
    env.close()
    print('[PASS] 4/6 Analytical balance live mass, tare offset, and net reading linkage verified')


def _run_ftir_workflow(spec: PaperTaskSpec):
    scene = build_lab_scene_ir(spec, real_scale=True)
    env = make_env(spec.paper_id, backend='kinematic', task_spec_override=(spec, scene))
    env.reset()
    for op in spec.operations:
        for st in op.skills:
            if st.skill == 'press_button':
                # This synthetic spectrum fixture tests target/specimen binding,
                # not the reachability of a key. Use the actual twin and mark
                # its receipt as a device action without physical certification.
                did = st.args['device_id']
                twin = env.devices[did]
                sid = twin.state.mounted_specimen_id
                now = env.backend.get_sim_time_s()
                r = twin.press_button(st.args['button'], sim_time_s=now,
                                      specimen_is_reference=env.specimen_map[sid].is_reference,
                                      specimen_state=env.sample_dynamics.specimens[sid])
                assert r['ok'] and r['receipt']['valid'], r
                env.verifier.record_lineage(dict(
                    action='press_button', **st.args, time_s=now, mounted_specimen_id=sid,
                    receipt_kind=r['receipt']['kind'], receipt_time_s=r['receipt']['time_s'],
                    interaction_channel='device_twin', button_contact_verified=False))
            else:
                r = _do(env, st.skill, st.args)
            assert r['ok'], f'Step failed: {st} -> {r}'
        rc = _do(env, 'complete_op', {'op_id': op.op_id})
        assert rc['ok'], f'complete_op failed: {op.op_id} -> {rc}'
    rep = env.verify()
    env.close()
    return rep


def test_5_scientific_target_pass_and_wrong_peak_reject() -> None:
    # 5a. Bound specimen with 1623 cm^-1 peak -> scientific_targets_verified = True & PASS!
    rep_ok = _run_ftir_workflow(_make_ftir_target_spec(bind_peak_cm1=1623.0))
    assert rep_ok.passed and rep_ok.checks.get('scientific_targets_verified') is True, f'Expected PASS: {rep_ok.checks} {rep_ok.scientific_target_results}'

    # 5b. Unbound generic specimen (reads 1085 cm^-1 instead of 1623 cm^-1!) -> MUST FAIL scientific target gate!
    rep_wrong_peak = _run_ftir_workflow(_make_ftir_target_spec(bind_peak_cm1=None))
    assert rep_wrong_peak.checks['all_branch_operations_completed'] is True
    assert rep_wrong_peak.checks['scientific_targets_verified'] is False
    assert rep_wrong_peak.passed is False, f'Wrong peak (1085 vs 1623) MUST fail scientific verification! {rep_wrong_peak.scientific_target_results}'
    print('[PASS] 5/6 Spectrum-fixture target gate passes 1623 cm-1 and rejects 1085 cm-1 fallback')


def _native_key_probe(env, aligned_key):
    """Drive a force-limited plunger along one key normal in an isolated MuJoCo fixture.

    The archived FTIR manifest supplies positions but no physical faces. These
    12 mm test pads exercise channel routing, not the installed console or G1.
    """
    import mujoco
    import numpy as np
    from sciencegym.backends.mujoco_backend import collect_control_loads, control_faces_xml

    dev = env.scene_ir.device_map()['dev_ftir']
    art = load_articulated_instrument(dev.device_type)
    centers = {k: env._physical_button_surface(dev, art, k)[0] for k in art['buttons_local_m']}
    _, normal = env._physical_button_surface(dev, art, aligned_key)
    axis = np.asarray(normal)
    origin = np.asarray(centers[aligned_key]) + .036 * axis
    pads = dict(buttons_local_m=centers, control_outward_normal=normal,
                control_faces={k: dict(radius_m=.006, depth_m=.002) for k in centers})
    faces = control_faces_xml('dev_ftir', pads, 1.)
    xml = f"""<mujoco>
      <option timestep=".0001" gravity="0 0 0"/>
      <worldbody>
        {''.join(faces.values())}
        <body name="probe" pos="{' '.join(map(str, origin))}">
          <joint type="slide" axis="{' '.join(map(str, axis))}"/>
          <geom name="tip" type="sphere" size=".002" mass=".01" conaffinity="4"/>
        </body>
      </worldbody>
    </mujoco>"""
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    controls = {model.geom(name).id: name for name in faces}
    tip = model.geom('tip').id

    def move_ee(xyz, robot_id=None):
        # Misalignment is physical: even a BACKGROUND request can strike SAMPLE.
        target = (np.asarray(xyz) - origin) @ axis
        loads = {}
        for _ in range(1600):
            data.qfrc_applied[0] = np.clip(250*(target-data.qpos[0]) - 3.2*data.qvel[0], -.6, .6)
            mujoco.mj_step(model, data)
            collect_control_loads(model, data, controls, {tip}, loads)
        assert not any(data.warning.number)
        move_ee.last_loads = loads
        return dict(ok=True, robot_id=robot_id, ee_xyz=data.geom_xpos[tip].tolist(), control_peak_n=loads)

    return move_ee


def test_6_interaction_channel_separation() -> None:
    spec = _make_ftir_target_spec(bind_peak_cm1=1623.0)
    scene = build_lab_scene_ir(spec, real_scale=True)
    env = make_env(spec.paper_id, backend='kinematic', task_spec_override=(spec, scene))
    env.reset()
    r_param = _do(env, 'set_parameter', {'device_id': 'dev_ftir', 'key': 'resolution_cm1', 'value': 4})
    assert r_param.get('interaction_channel') == 'software_api_parameter'
    r_read = _do(env, 'read_instrument', {'device_id': 'dev_ftir'})
    assert r_read.get('interaction_channel') == 'software_api_readout'
    _do(env, 'navigate', {'station_id': 'ws_ftir'})
    key = {'device_id': 'dev_ftir', 'button': 'BACKGROUND'}
    rejected = _do(env, 'press_button', key)
    assert not rejected['ok'] and rejected['button_contact']['reason'] == 'missing_native_key_force'
    assert rejected['interaction_channel'] == 'physical_button_contact_rejected'
    twin = env.devices['dev_ftir']
    before = len(twin.state.receipts)
    env.backend.move_ee = _native_key_probe(env, 'SAMPLE')
    wrong = _do(env, 'press_button', key)
    assert not wrong['ok'] and wrong['button_contact']['reason'] == 'other_key_contact', wrong
    wrong_force = wrong['button_contact']['control_peak_n']['dev_ftir_control_SAMPLE']
    assert wrong_force > 0 and len(twin.state.receipts) == before

    env.backend.move_ee = _native_key_probe(env, 'BACKGROUND')
    r_btn = _do(env, 'press_button', key)
    assert r_btn['ok'] and r_btn.get('interaction_channel') == 'physical_button_contact', f'Unexpected: {r_btn}'
    assert r_btn['receipt']['kind'] == 'background' and len(twin.state.receipts) == before + 1
    assert env.verifier.lineage_log[-1]['button_contact_verified']
    force = env.backend.move_ee.last_loads['dev_ftir_control_BACKGROUND']
    assert force > 0
    print(f'Native fixture peak N: wrong key {wrong_force:.5f}, intended key {force:.5f}')
    env.close()
    print('[PASS] 6/6 Software API, missing force and native wrong/right key contacts distinguished')


if __name__ == '__main__':
    test_1_real_1to1_commercial_scale_and_door_colliders()
    test_2_button_contact_negative_controls()
    test_3_labware_port_geometry_compatibility()
    test_4_analytical_balance_mass_tare_display_linkage()
    test_5_scientific_target_pass_and_wrong_peak_reject()
    test_6_interaction_channel_separation()
    print('\nALL 6/6 PHYSICAL FIDELITY & SCIENTIFIC TARGET ADVERSARIAL TESTS PASSED!')
