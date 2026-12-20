"""Offline FTIR checks. No MuJoCo stepping or rendering."""
import unittest
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import verify_ftir_flagship_g1_dex3 as ftir


class ContinuousEvidenceTests(unittest.TestCase):
    """Synthetic recorder layouts test aggregation only. No dynamics or successful run is inferred."""
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base/'live'
        self.root.mkdir()
        self.launch = dict(started_epoch=100.,timeout_pid=10,timeout_start='20')
        (self.base/'run_meta.json').write_text(json.dumps(self.launch))
        (self.root/'contract.json').write_bytes(b'{}')
        (self.root/'world.xml').write_bytes(b'<mujoco/>')
        self.meta = dict(steps=560, blocks=1, terminal='a'*64, dt=.0000125, mujoco='3.16.0',
            initial='c'*64, mjb_sha256='d'*64, navigation=[{'step':0}], active_key=[[0,-1]], planned_crouch_m=[[0,0]],
            world_sha256=ftir._sha256(self.root/'world.xml'), contract_sha256=ftir._sha256(self.root/'contract.json'),
            phases=[dict(segment=s,step=i*80,digest='b'*64) for i,s in enumerate(ftir.SEGMENTS)])
        self.replay = self.base/'replay.json'
        self.result = dict(native_replay_exact=True,steps=560,control_rows=7,device_updates=560,
            segments=ftir.SEGMENTS,terminal=self.meta['terminal'],world_sha256=self.meta['world_sha256'],
            contract_sha256=self.meta['contract_sha256'],physical=dict(
                checks=dict.fromkeys(ftir.REFERENCE_CHECKS,True),missing_physical_inputs=[],
                measured_actions_passed=True,complete_demo_qualified=True,independent_executions_required=2,
                reference_demo=dict(evaluated=True,passed=True,failed_checks=[]),
                task_outcome=dict(checks=dict.fromkeys(ftir.TASK_CHECKS,True),passed=True,incomplete=False,
                                  failure=None,native_steps=560),
                measurement_component=dict(passed=True,checks=dict(reference=True,witness=True,
                    configuration=True,linked_acquisition=True),
                    background=dict(object_id='pike_reference',configuration_id='cfg',sequence=0,
                                    physical_procedure_valid=True,started_s=.001,finished_s=.002),
                    sample=dict(object_id='optical_witness_white',configuration_id='cfg',
                                physical_procedure_valid=True,qualified_background_sequence=0,started_s=.003,finished_s=.005))))
        self.record()

    def record(self, omit=None, channels=44):
        archive = self.root/'native_chain.zip'
        with ZipFile(archive, 'w') as z:
            z.writestr('metadata.json',json.dumps(self.meta))
            z.writestr('plant.mjb',b'fixture')
            ctrl = np.zeros(7,dtype=[('step','<u8'),('ctrl','<f8',(channels,))])
            ctrl['step'] = np.arange(7)*80
            for name,a in [('before_forward',np.zeros(2)),('initial_integration',np.zeros(2)),('controls_0',ctrl)]:
                if name != omit:
                    with z.open(name+'.npy','w') as stream:
                        np.save(stream,a,allow_pickle=False)
        self.result['source_sha256'] = ftir._sha256(archive)

    def score(self):
        self.replay.write_text(json.dumps(self.result))
        return ftir.continuous_runs([(self.root,self.replay)])

    def test_two_launches_may_replay_identically(self):
        import shutil
        self.replay.write_text(json.dumps(self.result))
        copy = self.base/'second'
        shutil.copytree(self.root,copy/'live')
        pairs = [(self.root,self.replay),(copy/'live',copy/'replay.json')]
        for name in ('run_meta.json','replay.json'):
            shutil.copyfile(self.base/name,copy/name)
        single = ftir.continuous_runs(pairs[:1])
        self.assertEqual(single['verified_executions'],1)
        self.assertFalse(single['continuous_12_stage_verified'])
        self.assertEqual(ftir.continuous_runs(pairs)['verified_executions'],1)
        self.launch.update(started_epoch=101.,timeout_start='30')
        (copy/'run_meta.json').write_text(json.dumps(self.launch))
        self.assertTrue(ftir.continuous_runs(pairs)['continuous_12_stage_verified'])

    def test_missing_records_or_replay_coverage(self):
        for omit in ('before_forward','initial_integration','controls_0'):
            self.record(omit)
            self.assertEqual(self.score()['verified_executions'],0)
        self.record(channels=43)
        self.assertEqual(self.score()['verified_executions'],0)
        self.record()
        self.result['device_updates'] -= 1
        self.assertEqual(self.score()['verified_executions'],0)
        self.result['device_updates'] += 1
        del self.result['physical']['checks']['09b_transfer']
        self.assertEqual(self.score()['verified_executions'],0)

    def test_archive_and_receipt_binding(self):
        sample = self.result['physical']['measurement_component']['sample']
        sample['qualified_background_sequence'] = 1
        self.assertEqual(self.score()['verified_executions'],0)
        sample['qualified_background_sequence'] = 0
        self.result['source_sha256'] = '0'*64
        self.assertEqual(self.score()['verified_executions'],0)
        self.meta['phases'].pop(4)
        self.record()
        self.assertEqual(self.score()['verified_executions'],0)

    def test_policy_and_component_cannot_certify_reference(self):
        self.result['physical']['reference_demo'] = dict(evaluated=False,passed=False)
        row = self.score()['runs'][0]
        self.assertTrue(row['task_outcome']['passed'])
        self.assertFalse(row['reference_run_verified'])
        self.result = dict(passed=True,returncode=0)
        self.assertEqual(self.score()['verified_executions'],0)


class FlagshipEvidenceTests(unittest.TestCase):
    def test_right_hand_only(self):
        contacts = [(7, 10, 80.), (11, 7, 2.), (7, 11, 3.)]
        self.assertEqual(ftir.hand_push_force(contacts, 7, {11}), 3.)
        self.assertEqual(ftir.hand_push_force(contacts, 7, {12}), 0.)

    def test_supported_inside_pocket(self):
        boxes = [
            dict(name=name, pos=np.array(pos) / 1000, half_size=np.array(size) / 1000)
            for name, pos, size in [
                ('tray_floor_slab', (0, 0, -5), (55, 55, 6)),
                ('tray_wall_west', (-52, 0, 6), (3, 49, 5)),
                ('tray_wall_south', (0, -52, 6), (55, 3, 5)),
                ('tray_divider_y', (0, 0, 6), (3, 49, 5)),
                ('tray_divider_x', (0, 0, 6), (49, 3, 5)),
            ]
        ]
        center = np.array([-.026, -.026, .0135])
        extent = np.array([.0225, .0225, .0125])
        self.assertAlmostEqual(ftir.check_pocket_seating(center, extent, boxes, 1.), 0.)
        for offset, force in [((0, 0, 0), 0.), ((.002, 0, 0), 1.), ((0, 0, -.007), 1.)]:
            with self.assertRaises(ValueError):
                ftir.check_pocket_seating(center + offset, extent, boxes, force)

    def test_invalid_contract(self):
        kind = 'gold_reference'
        art = dict(kind=kind, real_dimensions_m=[.045, .045, .025],
                   _mesh_root='.', submeshes=[dict(obj=__file__)])
        for change in [dict(kind='coupon_plate'), dict(real_dimensions_m=[1, 1, 1]), {}]:
            with self.assertRaises(ValueError):
                ftir.check_accessory_contract(kind, {**art, **change})

    def test_compiled_cad(self):
        try:
            import mujoco
        except ImportError:
            self.skipTest('Requires MuJoCo and the external FTIR CAD package')
        loaded = {}
        for k in ftir.FTIR_9_INTERACTIVE_KINDS:
            art = ftir.load_labware_asset_contract(k)
            ftir.check_accessory_contract(k, art)
            loaded[k] = dict(n_submeshes=len(art['submeshes']), real_dimensions_m=art['real_dimensions_m'])
        spec = ftir.build_ftir_flagship_spec()
        scene = ftir.build_lab_scene_ir(spec, bench_layout='standard', real_scale=True)
        xml, _ = ftir.compile_scene_to_mjcf(scene, ftir.create_embodiment('legged_humanoid'))
        model = mujoco.MjModel.from_xml_string(xml)
        ftir.check_compiled_accessories(model, spec, scene, loaded)
        audit = ftir.tool_contact_audit(model)
        for oid in ('tool_vac_pen', 'tool_tweezers'):
            self.assertEqual(audit[oid]['interface_status'], 'incompatible')
            self.assertIn('single_rigid_box', audit[oid]['incompatibilities'])
        pen = audit['tool_vac_pen']
        self.assertEqual(len(pen['missing']), 9)
        self.assertEqual(pen['box_cross_section_minus_assumed_diameter_m'], [.0094, .0054])
        self.assertEqual(audit['tool_tweezers']['sole_box_dimensions_m'], [.02, .14, .015])
        mesh = model.mesh('lw_spec_gold_ref_m01')
        model.mesh_scale[mesh.id, 0] = 0.5
        with self.assertRaises(ValueError):
            ftir.check_compiled_accessories(model, spec, scene, loaded)


if __name__ == '__main__':
    unittest.main()
