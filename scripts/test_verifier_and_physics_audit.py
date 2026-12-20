#!/usr/bin/env python3
"""Adversarial regression suite for ScienceGym v2 Evidence-Based Verifier & Tiered Physics Audit.

Directly covers independent audit requirements:
  1. No-op `complete_op` spam must accept 0 operations and fail 100% of episodes.
  2. Reusing a single instrument execution to claim two distinct operations must fail.
  3. Equivalent alternative orderings & button synonyms must still PASS cleanly.
  4. Non-dynamics backends (offline OpenUSD / kinematic) must report None for unmeasured
     dynamic contact metrics and FAIL `verify(require_dynamic_contact=True)`.
  5. Tamper-evident SHA-256 hash chain in `CoevolutionLedger` catches history edits.
  6. When MuJoCo is available, injected `d.qpos` object teleportation must increment
     `object_teleport_count` and FAIL `audit_runtime_physics()`.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sciencegym.coevolution.firewall import HARD_PHYSICS_BASELINE
from sciencegym.coevolution.ledger import CoevolutionLedger, CoevolutionRoundCheckpoint, FeedbackTicket
from sciencegym.env.oracle_solver import run_oracle
from sciencegym.env.sciencegym_env import make_env
from sciencegym.pipeline.protocol_schema import compile_protocol_dict_to_task_spec
from sciencegym.schema.paper_compiler import build_lab_scene_ir


def _load_compiled(pid: str):
    fp = REPO_ROOT / 'tasks' / 'compiled_100' / f'{pid}.json'
    rec = json.loads(fp.read_text(encoding='utf-8'))
    spec = compile_protocol_dict_to_task_spec(rec)
    scene_ir = build_lab_scene_ir(spec, bench_layout='standard')
    return spec, scene_ir


def test_noop_complete_op_rejected() -> None:
    for pid in ('p_pmc13066400_moisture_cspbi3', 'p_pmc13076675_pnu_network'):
        spec, scene_ir = _load_compiled(pid)
        for mode in ('all_mobile', 'hybrid_workcell'):
            env = make_env(pid, backend='isaacsim', embodiment='wheeled_humanoid', deployment_mode=mode, task_spec_override=(spec, scene_ir))
            env.reset()
            accepted = 0
            for op_id in env.branch.operation_ids:
                _, _, _, _, info = env.step({'skill': 'complete_op', 'args': {'op_id': op_id}})
                if info['step_result'].get('ok'):
                    accepted += 1
            rep = env.verify()
            assert accepted == 0, f'Expected 0 no-op ops accepted on {pid}/{mode}, got {accepted}'
            assert not rep.passed, f'No-op episode falsely passed on {pid}/{mode}'
            assert not rep.checks['all_branch_operations_completed']
            env.close()
    print('[PASS] 1/5 No-op complete_op negative control rejected (0 ops accepted, 0/4 passed)')


def test_alternative_ordering_and_button_synonym_allowed() -> None:
    # Execute p_pmc13066400_moisture_cspbi3 swapping set_parameter ordering and substituting START -> RUN
    pid = 'p_pmc13066400_moisture_cspbi3'
    spec, scene_ir = _load_compiled(pid)
    env = make_env(pid, backend='isaacsim', embodiment='wheeled_humanoid', deployment_mode='all_mobile', task_spec_override=(spec, scene_ir))
    env.reset()
    op_map = spec.operation_map()
    for op_id in env.branch.operation_ids:
        op = op_map[op_id]
        steps = [s for s in op.skills if s.skill != 'complete_op']
        # Reorder: move all set_parameter calls to the start of each operation and swap START -> RUN
        param_steps = [s for s in steps if s.skill == 'set_parameter']
        other_steps = [s for s in steps if s.skill != 'set_parameter']
        for st in param_steps + other_steps:
            args = dict(st.args)
            if st.skill == 'press_button' and str(args.get('button', '')).upper() == 'START':
                args['button'] = 'RUN'
            _, _, _, _, info = env.step({'skill': st.skill, 'args': args, 'robot_id': st.robot_id})
            assert info['step_result']['ok'], f'Alternative valid step failed on {op_id}: {info}'
        _, _, _, _, info = env.step({'skill': 'complete_op', 'args': {'op_id': op_id}})
        assert info['step_result']['ok'], f'Alternative valid op rejected on {op_id}: {info}'
    rep = env.verify()
    assert rep.passed, f'Valid alternative ordering failed verification: {rep.checks}'
    env.close()
    print('[PASS] 2/5 Equivalent alternative ordering & button synonym (START->RUN) passes cleanly')


def test_offline_usd_and_kinematic_block_dynamic_cert() -> None:
    pid = 'p_pmc13066400_moisture_cspbi3'
    spec, scene_ir = _load_compiled(pid)
    for backend in ('isaacsim', 'kinematic'):
        env = make_env(pid, backend=backend, embodiment='wheeled_humanoid', deployment_mode='all_mobile', task_spec_override=(spec, scene_ir))
        res, _ = run_oracle(env)
        assert res.passed
        audit = env.backend.audit_runtime_physics()
        assert audit.verification_tier != 'dynamics'
        assert audit.dynamic_contact_verified is False
        assert audit.robot_env_collision_count is None
        assert audit.max_grasp_contact_gap_m is None
        assert audit.max_place_error_m is None
        assert audit.max_lid_contact_gap_m is None
        assert audit.object_teleport_count is None
        rep_scene = env.verify(require_dynamic_contact=False)
        assert rep_scene.passed and not rep_scene.dynamic_contact_verified
        rep_dyn = env.verify(require_dynamic_contact=True)
        assert not rep_dyn.passed, f'{backend} must NOT pass require_dynamic_contact=True'
        assert rep_dyn.checks['zero_robot_env_collisions'] is False
        assert rep_dyn.checks['zero_telekinetic_grasps'] is False
        assert rep_dyn.checks['zero_object_teleports'] is False
        env.close()
    print('[PASS] 3/5 Offline USD & kinematic tiers emit None for unmeasured metrics and block dynamic certification')


def test_ledger_hash_chain_tamper_detection() -> None:
    with tempfile.TemporaryDirectory() as td:
        lp = Path(td) / 'ledger.jsonl'
        ledger = CoevolutionLedger(lp)
        ledger.append(FeedbackTicket(
            ticket_id='TKT-TEST-1', round_idx=1, category='sim_asset_defect',
            filed_by='audit', assigned_to='physics_verifier', severity='high',
            title='test', evidence='test', status='verified_closed',
        ))
        ledger.append(CoevolutionRoundCheckpoint(
            round_idx=1, label='r1', gates=HARD_PHYSICS_BASELINE,
            articulated_instrument_count=14, certified_204_pass_rate=1.0,
        ))
        ok, errs = ledger.verify_hash_chain()
        assert ok and not errs, errs
        # Tamper with first entry title in place
        raw = lp.read_text(encoding='utf-8').replace('"title": "test"', '"title": "tampered"')
        lp.write_text(raw, encoding='utf-8')
        ok2, errs2 = ledger.verify_hash_chain()
        assert not ok2 and len(errs2) >= 1, 'Tampered ledger was not caught!'
    print('[PASS] 4/5 CoevolutionLedger SHA-256 hash chain verifies clean histories and catches byte edits')


def test_mujoco_teleport_injection_if_available() -> None:
    try:
        import mujoco  # noqa: F401
    except Exception:
        print('[SKIP] 5/5 MuJoCo not installed locally (run on 4090 to verify teleport injection)')
        return
    pid = 'p_pmc13066400_moisture_cspbi3'
    spec, scene_ir = _load_compiled(pid)
    env = make_env(pid, backend='mujoco', embodiment='wheeled_humanoid', deployment_mode='all_mobile', task_spec_override=(spec, scene_ir))
    env.reset()
    # Directly teleport an unheld free-joint specimen by +0.25 m in X
    oid = next(iter(env.backend._obj_body_map.keys()))
    bid = env.backend._obj_body_map[oid]
    jnt_id = int(env.backend.m.body_jntadr[bid])
    qadr = int(env.backend.m.jnt_qposadr[jnt_id])
    env.backend.d.qpos[qadr] += 0.25
    env.backend._sim_step()
    audit = env.backend.audit_runtime_physics()
    assert audit.verification_tier == 'dynamics'
    assert audit.object_teleport_count is not None and audit.object_teleport_count >= 1
    assert len(audit.teleport_events) >= 1
    assert not audit.passed, 'Injected teleportation MUST fail audit_runtime_physics()!'
    rep = env.verify(require_dynamic_contact=True)
    assert not rep.passed and not rep.checks['zero_object_teleports']
    env.close()
    print('[PASS] 5/5 MuJoCo injected object teleportation detected and blocked certification')


# Small semantic projections of static operations. Device names are test roles,
# not deployed robots. Numeric fixtures below test equality/units only. Unknown
# paper parameters are represented by synthetic card IDs, not inferred settings.
# Each row names a family, operation, event class, expected role and operand.
_PROBES = [
    ('acoustic', 'SIGNAL_SET', 'parameter', 'generator', ('waveform', 'waveform_card_A')),
    ('actuator_metrology', 'CAPTURE_BEFORE', 'read', 'A_IMAGE_STATION', 'before_frame'),
    ('afm_metrology', 'MOUNT_COUPON', 'mount', 'probe_fixture', 'cylindrical_coupon'),
    ('arcmorph', 'R04', 'mount', 'loading_carrier', 'stock'),
    ('atmospheric_optics', 'ALIGN_READOUT', 'read', 'alignment_service', 'sensor_geometry'),
    ('beaded', 'TOOL_CHANGE', 'pick', 'indenter_station', 'new_indenter'),
    ('bianisotropic', 'POINT_ACQUIRE', 'read', 'field_probe', 'scan_point'),
    ('chiral', 'HAND_TOOL', 'pick', 'tool_rack', 'blunt_probe'),
    ('cold_shape', 'DMA_WAIT', 'wait', 'dma_service', 2.5),
    ('conformal', 'R09', 'read', 'synchronised_acquisition', 'cycle'),
    ('cooling', 'OPT_SCAN', 'pair', 'optical_port', ('OPT_MOUNT', 'component')),
    ('dispim', 'O041', 'parameter', 'D-A20', ('offset_preset', 'scout_pair')),
    ('edge', 'SWEEP_CONFIG', 'parameter', 'source_controller', ('frequency_list', 'sweep_card')),
    ('emvp', 'O_UVVIS_SCAN', 'read', 'uvvis', 'spectrum'),
    ('fibre', 'TEST_MOUNT', 'mount', 'mechanical_tester', 'numbered_sibling'),
    ('frictional', 'R08', 'read', 'synchronised_camera', 'pattern'),
    ('gear', 'PHASE_SET', 'parameter', 'rotation_adapter', ('phase', 'scheduled_phase')),
    ('granular_assembly', 'DSC_LOAD', 'mount', 'photo_dsc', 'reference_pan'),
    ('horn_acoustics', 'SOURCE_SET', 'parameter', 'source_controller', ('frequency_hz', 1000)),
    ('hydrogel_optical', 'FORM_READOUT', 'read', 'formulation_service', 'service_receipt'),
    ('laser_control', 'ACQUIRE_HETERODYNE', 'read', 'A_REFERENCE_CHAIN', 'heterodyne_record'),
    ('lockable_origami', 'ACQUIRE_RECORDS', 'read', 'A_ACQUISITION_RECORDS', 'compression_record'),
    ('martian_geophysics', 'GLASS_QC_READ_RECEIPT', 'read', 'qc_service', 'glass_lot_qc'),
    ('mechanical_backprop', 'WEIGHT_CHECK', 'read', 'balance', 'verified_mass'),
    ('mechanical_logic', 'OUTPUT_READ', 'read', 'DAQ', 'signed_position'),
    ('microscopy', 'tub_confocal', 'read', 'microscope', 'image'),
    ('microsphere', 'R08', 'read', 'reflection_station', 'reflection_image'),
    ('midinfrared', 'R07', 'read', 'calibration_station', 'object_removed_frame'),
    ('origami_memory', 'COMPRESSION_ACQUIRE', 'pair', 'stage', ('CELL_MOUNT', 'cell')),
    ('perovskite', 'INCOMING_LOAD', 'mount', 'service_drawer', 'carrier'),
    ('prismatic', 'COMP_CONFIG', 'parameter', 'compression_control', ('displacement', 'program_card')),
    ('qha', 'R12', 'read', 'measurement_records', 'measurement_bundle'),
    ('ring_origami', 'PRINT_SET', 'parameter', 'printer', ('recipe', 'approved_recipe')),
    ('scattering', 'R08', 'read', 'branch_service', 'branch_record'),
    ('solar_water', 'OPTICAL_ACQUIRE', 'pair', 'optical_stage', ('MOUNT', 'specimen')),
    ('sucrose_metrology', 'LOG_TEMPERATURE', 'read', 'A_OPTICAL_ENCLOSURE', 'temperature'),
    ('thermalmeta', 'P12', 'read', 'observation_service', 'transient_series'),
    ('thermal_jamming', 'XCT_ACQUIRE', 'pair', 'xct', ('XCT_MOUNT', 'assembly')),
    ('thermoelectric', 'CONTACT_SCAN', 'pair', 'S1331_fixture', ('CONTACT_MOUNT', 'segment_carrier')),
    ('transistor', 'ACQUIRE', 'pair', 'measurement_station', ('MOUNT', 'specimen')),
    ('varactor', 'VERIFY_THERMAL_RECORD', 'read', 'A_CRYOSTAT_SERVICE', 'thermal_record'),
    ('wavefront', 'CAL_ACQUIRE', 'pair', 'DAQ', ('CAL_MOUNT', 'reference')),
    ('wetting', 'R01_O04', 'read', 'A03', 'service_receipt'),
    ('woven', 'ACQUIRE_TEST_DATA', 'read', 'A_ACQUISITION_RECORDS', 'test_data'),
]

def paper1_evidence_cases():
    """Project selected obligations, not complete protocols, into the runtime schema."""
    from sciencegym.backends.base import RuntimePhysicsAudit
    from sciencegym.devices.base import DeviceSpec, DeviceTwin
    from sciencegym.env.verifier import ExperimentVerifier
    from sciencegym.schema.task_spec import (
        BranchSpec, ContractSpec, OperationSpec, PaperTaskSpec, SkillStep, SpecimenSpec, ToolSpec,
    )

    root = REPO_ROOT / 'viewer/task_explorer_v1/data'
    assert {k for k, *_ in _PROBES} == {p.stem for p in root.glob('*.json')}
    for family, oid, kind, dev, operand in _PROBES:
        source = json.loads((root / f'{family}.json').read_text(encoding='utf-8'))
        rows = {op['id']: op for op in source['operations']}
        operations = []
        history = []
        targets = []

        def operation(op_id, skill, event, **extra):
            row = rows[op_id]  # A renamed or dropped source obligation must break the fixture.
            operations.append(OperationSpec(op_id, row['title'], row['stage'], 'bench',
                                            device_id=dev, skills=[skill], **extra))
            history.append((op_id, dict(event, time_s=float(len(history) + 1))))

        if kind == 'parameter':
            key, value = operand
            operation(oid, SkillStep('set_parameter', dict(device_id=dev, key=key, value=value)),
                      dict(action='set_parameter', device_id=dev, key=key, value=value))
            defects = ['wrong_key', 'wrong_value', 'missing_value', 'wrong_device',
                       'corrected', 'overwritten']
        elif kind == 'pick':
            operation(oid, SkillStep('pick', dict(object_id=operand)),
                      dict(action='pick', object_id=operand), tool_ids=[operand])
            defects = ['wrong_tool', 'wrong_action', 'missing_object']
        elif kind == 'mount':
            operation(oid, SkillStep('mount', dict(device_id=dev, object_id=operand)),
                      dict(action='mount', device_id=dev, object_id=operand), specimen_ids=[operand])
            defects = ['wrong_specimen', 'wrong_device', 'missing_object']
        elif kind == 'wait':
            operation(oid, SkillStep('wait_process', dict(device_id=dev, duration_s=operand)),
                      dict(action='wait_process', device_id=dev, duration_s=operand))
            defects = ['short_dwell', 'missing_duration', 'wrong_device']
        else:
            specimen = None
            if kind == 'pair':
                prerequisite, specimen = operand
                operation(prerequisite, SkillStep('mount', dict(device_id=dev, object_id=specimen)),
                          dict(action='mount', device_id=dev, object_id=specimen), specimen_ids=[specimen])
                defects = ['skip_mount', 'reversed_declarations', 'early_read', 'wrong_specimen',
                           'missing_record']
            else:
                # The synthetic scalar represents record presence, not a measured paper result.
                targets = [dict(device_id=dev, metric=operand)]
                defects = ['missing_record', 'wrong_metric', 'missing_read_flag', 'wrong_device']
            operation(oid, SkillStep('read_instrument', dict(device_id=dev)),
                      dict(action='read_instrument', device_id=dev, mounted_specimen_id=specimen, has_reading=True),
                      requires_ops=[prerequisite] if kind == 'pair' else [])
            defects.append('empty_readout')
            if family == 'actuator_metrology':
                operations[-1].requires_calibration_of = [dev]
                defects.extend(['absent_calibration_device', 'invalid_calibration', 'nonfinite_metric'])
            if family == 'midinfrared':
                operations[-1].requires_background_of = [dev]
                defects.extend(['absent_background_device', 'invalid_background'])
            if family == 'microscopy':
                # A second capture is distinct even when it uses the same camera.
                operation('tub_widefield', SkillStep('read_instrument', dict(device_id=dev)),
                          dict(action='read_instrument', device_id=dev, mounted_specimen_id=None,
                               has_reading=True))
                defects = ['stale_reading', 'missing_read_flag', 'empty_readout']


        ids = [op.op_id for op in operations]
        branch = BranchSpec('fragment', rows[oid]['title'], ids)
        samples = [SpecimenSpec(sid, sid, 'sample', 'bench') for op in operations for sid in op.specimen_ids]
        tools = [ToolSpec(tid, tid, 'handheld', 'bench') for op in operations for tid in op.tool_ids]
        spec = PaperTaskSpec(family, source['title'], source['doi'], 'semantic_fixture', 'bounded_subset',
                             source['source_folder'], ['bench'], {dev: 'fixture'}, {dev: 'bench'},
                             samples, tools, operations, [branch], ContractSpec(ids, scientific_targets=targets))
        for defect in ['valid', 'omit_event', *defects]:
            verifier = ExperimentVerifier(spec, branch)
            devices = {dev: DeviceTwin(dev, DeviceSpec('fixture', dev, 'workbench', (.1,)*3, (1.,)*4))}
            events = [(op_id, dict(ev)) for op_id, ev in history]
            last = events[-1][1]
            if defect == 'corrected':
                verifier.record_lineage(dict(last, value='superseded_card', time_s=0.))
            elif defect.startswith('absent_'):
                devices.clear()
            elif defect == 'invalid_calibration':
                devices[dev].state.calibrated = False
            elif defect == 'invalid_background':
                devices[dev].state.background_valid = False
            elif defect == 'wrong_key':
                last['key'] += '_other'
            elif defect == 'wrong_value':
                last['value'] = 1001 if isinstance(value, int) else 'other_card'
            elif defect == 'missing_value':
                del last['value']
            elif defect == 'wrong_device':
                last['device_id'] = dev + '_other'
            elif defect in ('wrong_tool', 'wrong_specimen'):
                field = 'mounted_specimen_id' if kind == 'pair' else 'object_id'
                last[field] += '_other'
            elif defect == 'wrong_action':
                last['action'] = 'place'
            elif defect == 'missing_object':
                del last['object_id']
            elif defect == 'short_dwell':
                last['duration_s'] /= 10
            elif defect == 'missing_duration':
                del last['duration_s']
            elif defect == 'empty_readout':
                last['has_reading'] = False
            elif defect == 'missing_read_flag':
                del last['has_reading']
            elif defect == 'skip_mount':
                events.pop(0)
            elif defect == 'reversed_declarations':
                events.reverse()

            def observe(ev):
                verifier.record_lineage(ev)
                if ev['action'] == 'read_instrument' and defect != 'missing_record':
                    metric = operand if kind == 'read' and defect != 'wrong_metric' else 'unrelated'
                    verifier.record_reading(
                        device_id=ev['device_id'], specimen_id=ev['mounted_specimen_id'],
                        reading={metric: float('nan') if defect == 'nonfinite_metric' else 1.0},
                        calibrated=True, background_valid=True,
                        time_s=1.0 if defect == 'stale_reading' else ev['time_s'])

            if defect == 'early_read':
                # Correct declaration order cannot repair physically reversed evidence.
                last['time_s'] = .5
                observe(last)
            rejected = []
            for op_id, event in events:
                if event is not last or defect not in ('omit_event', 'early_read'):
                    observe(event)
                if defect == 'overwritten':
                    verifier.record_lineage(dict(event, value='superseded_card', time_s=2.))
                answer = verifier.mark_operation_complete(op_id, devices)
                if not answer['ok']:
                    rejected.append(answer['error'])
            result = verifier.evaluate(
                backend_name='synthetic', embodiment_id='none', devices=devices, held_object_ids=[],
                physics_audit=RuntimePhysicsAudit('synthetic', 'none', 0., 0, verification_tier='kinematic'),
                sim_time_s=3., total_steps=len(events))
            yield dict(family=family, ops=ids, kind=kind, defect=defect,
                       expected=defect in ('valid', 'corrected'),
                       actual=result.passed, reasons=rejected or [k for k,v in result.checks.items() if not v])


def compiled_device_cases():
    """Real compiled operations with synthetic lineage and actual DeviceTwin read semantics."""
    from dataclasses import replace
    from types import SimpleNamespace
    from sciencegym.backends.base import RuntimePhysicsAudit
    from sciencegym.devices.catalog import create_device_twin
    from sciencegym.env.sciencegym_env import ScienceGymEnv
    from sciencegym.env.verifier import ExperimentVerifier
    from sciencegym.schema.task_spec import BranchSpec, ContractSpec

    tandem = 'p_pmc12886971_perovskite_tandem'
    scanner = 'p_pmc13523496_fractal_msi'
    for pid, oid, positives, negatives in (
        (tandem, 'op_6_jv_eqe_control_and_target',
         ['valid', 'reverse_keys', 'corrected_before_run', 'repeat_valid_run', 'reversed_samples'],
         ['omit_second_read', 'late_parameters', 'overwrite_before_second', 'read_first_twice',
          'stale_first_record', 'missing_second_dwell']),
        (tandem, 'op_5_simulator_calibration',
         ['calibration_status', 'calibration_after_sample'], ['missing_receipt', 'invalid_receipt']),
        (scanner, 'op_4_zen_intensity_normalization_export',
         ['export_after_unload', 'export_after_swap'], ['unrelated_slide', 'unrelated_cached_slide', 'no_cached_result']),
    ):
        path = REPO_ROOT / 'tasks' / 'compiled_100' / f'{pid}.json'
        spec = compile_protocol_dict_to_task_spec(json.loads(path.read_text(encoding='utf8')))
        op = spec.operation_map()[oid]
        branch = BranchSpec('instance', op.title, [oid])
        spec = replace(spec, operations=[op], branches=[branch], contract=ContractSpec([oid]))
        did = op.device_id
        for variant in positives + negatives:
            verifier = ExperimentVerifier(spec, branch)
            device = create_device_twin(did, spec.device_types[did])
            clock = 0.
            host = SimpleNamespace(devices={did: device}, verifier=verifier,
                                   backend=SimpleNamespace(get_sim_time_s=lambda: clock))
            steps = [(step.skill, step.args) for step in op.skills]
            params = [x for x in steps if x[0] == 'set_parameter']
            if variant == 'late_parameters':
                steps = [x for x in steps if x[0] != 'set_parameter'] + params
            elif variant == 'reverse_keys':
                steps = params[::-1] + [x for x in steps if x[0] != 'set_parameter']
            elif variant == 'corrected_before_run':
                steps.insert(0, ('set_parameter', dict(params[0][1], value=-1)))
            elif variant == 'reversed_samples':
                rest = [x for x in steps if x[0] != 'set_parameter']
                split = next(i for i,x in enumerate(rest) if x[0] == 'unmount') + 1
                steps = params + rest[split:] + rest[:split]
            elif variant == 'repeat_valid_run':
                first = next(i for i,x in enumerate(steps) if x[0] == 'press_button')
                steps[first:first] = steps[first:first+2]
            if pid == scanner:
                # Create an earlier acquisition, then export after removing the slide.
                slide = 'unrelated_slide' if variant.startswith('unrelated') else op.specimen_ids[0]
                assert device.press_button('ALIGN', sim_time_s=0.)['ok']
                if variant != 'no_cached_result':
                    assert device.mount_specimen(slide)['ok']
                    verifier.record_lineage(dict(action='mount', device_id=did, object_id=slide, time_s=.1))
                    assert device.press_button('CAPTURE', sim_time_s=.25)['ok']
                    if variant != 'unrelated_slide':
                        assert device.unmount_specimen(slide)['ok']
                        verifier.record_lineage(dict(action='unmount', device_id=did, object_id=slide, time_s=.4))
                        if variant == 'export_after_swap':
                            assert device.mount_specimen('next_slide')['ok']
                            verifier.record_lineage(dict(action='mount', device_id=did,
                                                         object_id='next_slide', time_s=.5))
            elif len(op.specimen_ids) > 1 or variant == 'calibration_after_sample':
                assert device.press_button('CAL', sim_time_s=0.)['ok']
                if variant == 'calibration_after_sample':
                    assert device.press_button('ACQUIRE', sim_time_s=.1)['ok']

            source_ok = True
            first_record = None
            for action, args in steps:
                clock += 1.
                sid = device.state.mounted_specimen_id
                second = sid == 'spec_nbg_edadi_coupon'
                event = dict(args, action=action, time_s=clock)
                if action == 'mount':
                    assert device.mount_specimen(args['object_id'])['ok']
                elif action == 'unmount':
                    assert device.unmount_specimen(args['object_id'])['ok']
                elif action == 'set_parameter':
                    assert device.set_parameter(args['key'], args['value'])['ok']
                elif action == 'press_button':
                    if second and variant == 'overwrite_before_second':
                        assert device.set_parameter('scan_rate_mv_s', 10)['ok']
                        verifier.record_lineage(dict(action='set_parameter', device_id=did, time_s=clock-.1,
                                                     key='scan_rate_mv_s', value=10))
                    result = device.press_button(args['button'], sim_time_s=clock)
                    assert result['ok'], result
                    event.update(mounted_specimen_id=sid, receipt_kind=result['receipt']['kind'],
                                 receipt_time_s=result['receipt']['time_s'])
                elif action == 'wait_process':
                    if second and variant == 'missing_second_dwell':
                        continue
                    event['mounted_specimen_id'] = sid
                elif action == 'read_instrument':
                    if second and variant in ('omit_second_read', 'read_first_twice'):
                        continue
                    if second and variant == 'stale_first_record':
                        device.state.last_reading = first_record
                    if not second:
                        first_record = device.state.last_reading
                    if variant == 'missing_receipt':
                        device.state.receipts.clear()
                    if variant == 'invalid_receipt':
                        device.state.receipts[-1]['valid'] = False
                    response = ScienceGymEnv._execute_skill(host, action, args)
                    if variant.startswith('calibration_'):
                        source_ok = (response['reading'] is None
                                     and (response.get('receipt') or {}).get('kind') == 'calibration')
                    if variant in ('export_after_unload', 'export_after_swap'):
                        record = verifier.observed_readings[-1]
                        source_ok = record['specimen_id'] == slide and record['time_s'] == .25
                    if variant == 'read_first_twice':
                        clock += .1
                        ScienceGymEnv._execute_skill(host, action, args)
                    continue
                verifier.record_lineage(event)
            if device.state.mounted_specimen_id is not None:
                device.unmount_specimen()
            answer = verifier.mark_operation_complete(oid, host.devices)
            report = verifier.evaluate(backend_name='synthetic', embodiment_id='none', devices=host.devices,
                                       held_object_ids=[], physics_audit=RuntimePhysicsAudit(
                                           'synthetic', 'none', 0., 0, verification_tier='kinematic'),
                                       sim_time_s=clock, total_steps=len(verifier.lineage_log))
            yield dict(family=pid, ops=[oid], kind='compiled_device', defect=variant,
                       expected=variant in positives, actual=report.passed and source_ok,
                       verifier_passed=report.passed, source_preserved=source_ok,
                       reasons=(['source_not_preserved'] if not source_ok else [])
                               + ([] if answer['ok'] else [answer['error']]))


def test_paper1_evidence(output=None):
    cases = [*paper1_evidence_cases(), *compiled_device_cases()]
    errors = [c for c in cases if c['expected'] != c['actual']]
    if output:
        import hashlib
        source_files = [Path(__file__).resolve(), REPO_ROOT / 'sciencegym/env/verifier.py',
                        REPO_ROOT / 'sciencegym/env/sciencegym_env.py']
        Path(output).write_text(json.dumps(dict(
            source_sha256={p.relative_to(REPO_ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in source_files},
            evaluator='sciencegym.env.verifier.ExperimentVerifier',
            families=len(_PROBES),
            compiled_device_regressions=sum(c['kind']=='compiled_device' for c in cases),
            valid=sum(c['expected'] for c in cases),
            invalid=sum(not c['expected'] for c in cases),
            false_accepts=sum(not c['expected'] for c in errors),
            false_rejects=sum(c['expected'] for c in errors),
            scope="44 static families projected into operation fragments plus separate compiled device regressions. No robot execution or family-level certification.",
            cases=cases), ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(f'{len(cases)} projected histories, {len(errors)} mismatches')
    assert not errors, errors[:3]


if __name__ == '__main__':
    if sys.argv[1:2] == ['--paper1-evidence']:
        test_paper1_evidence(*sys.argv[2:])
        sys.exit(0)
    test_noop_complete_op_rejected()
    test_alternative_ordering_and_button_synonym_allowed()
    test_offline_usd_and_kinematic_block_dynamic_cert()
    test_ledger_hash_chain_tamper_detection()
    test_mujoco_teleport_injection_if_available()
    print('ALL VERIFIER & PHYSICS AUDIT ADVERSARIAL TESTS PASSED!')
