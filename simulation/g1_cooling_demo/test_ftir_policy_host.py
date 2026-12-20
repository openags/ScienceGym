"""Interface checks only. No plant stepping or FTIR qualification."""
import base64
import io
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import mujoco
import numpy as np

import run_ftir_policy as host
import evaluate_ftir_policies as batch


class ComparisonTest(unittest.TestCase):
    def test_shared_inputs_failures_and_changed_budget_or_scorer(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            public = root/'actor_bundle/model'
            public.mkdir(parents=True)
            stage = root/'placement/stage78'
            stage.mkdir(parents=True)
            for path in (root/'contract.json', root/'world.xml', root/'laboratory_import.json',
                         stage/'contract.json', stage/'prepared_setup_review.json',
                         public/'world.xml', root/'actor_isolation.json'):
                path.write_text('{}')
            policies = {name: root/name for name in ('a','b')}
            for folder in policies.values():
                folder.mkdir()
                (folder/'main.py').write_text('# fixture')
            args = SimpleNamespace(prepared=root, public=public, output=root, model_cache=root/'models',
                                   budget_s=.002, response_timeout_s=1., instrument_contract=None, setup=None)
            with patch.object(batch,'episode',side_effect=[TimeoutError('late response'),
                    dict(scored=True,passed=False,failure='not withdrawn')]) as attempt:
                with patch('sys.stdout',io.StringIO()):
                    batch.compare(args,policies)
                summary = json.loads((root/'summary.json').read_bytes())
                self.assertEqual((summary['processed'],summary['scored'],summary['passed']),(2,1,0))
                self.assertIn('late response',summary['policies']['a']['failure'])
                self.assertEqual([c.args[1] for c in attempt.call_args_list],list(policies.values()))
                scorer = root/'scorer.py'
                scorer.write_text('# different scoring rules')
                with patch.object(batch.native_chain_replay,'__file__',str(scorer)):
                    with self.assertRaisesRegex(ValueError,'Inputs changed'):
                        batch.compare(args,policies)
                self.assertEqual(attempt.call_count,2)
                args.budget_s=.003
                with self.assertRaisesRegex(ValueError,'Inputs changed'):
                    batch.compare(args,policies)
                self.assertEqual(attempt.call_count,2)

    def test_stopped_native_episode_without_task_evidence_fails(self):
        from test_ftir_process import PolicyRecordingTest
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = root/'actor'
            policy.mkdir()
            (policy/'main.py').write_text('# fixture')
            args = SimpleNamespace(prepared=root, model_cache=root/'models', budget_s=.002,
                                   instrument_contract=None, setup=None)
            recorder = PolicyRecordingTest().recorder(root)
            recorder.meta['policy_interface'] = dict(entry_sha256=batch.sha(policy/'main.py'),
                                                      public_xml_sha256='fixture')
            recorder.policy_step(np.zeros(43))
            recorder.finish(model_cache=args.model_cache)
            batch.save(root/'policy_record.json', dict(recorded=True, termination='policy_stop',
                       native_steps=80, mjb_sha256=recorder.meta['mjb_sha256']))
            config = dict(contract=batch.sha(root/'contract.json'), world=batch.sha(root/'world.xml'),
                          public_xml='fixture', steps=160)
            outcome = batch.episode(root, policy, args, config)
            self.assertTrue(json.loads((root/'result.json').read_bytes())['native_replay_exact'])
            self.assertEqual(outcome['native_steps'], 80)
            self.assertEqual(outcome['termination'], 'policy_stop')
            self.assertFalse(outcome['passed'])
            self.assertFalse(outcome['scored'])
            self.assertIn('missing_task_evidence', outcome['failure'])

    def test_only_task_outcome_scores_and_finished_replay_is_reused(self):
        with TemporaryDirectory() as tmp:
            from zipfile import ZipFile
            root = Path(tmp)
            (root/'main.py').write_text('# fixture')
            config = dict(contract='contract', world='scene', public_xml='public', steps=160)
            archive = root/'native_chain.zip'
            with ZipFile(archive,'w') as z:
                z.writestr('metadata.json', json.dumps(dict(steps=80, episode_budget_steps=160,
                    contract_sha256='contract', world_sha256='scene', mjb_sha256='model',
                    policy_interface=dict(entry_sha256=batch.sha(root/'main.py'), public_xml_sha256='public'))))
            batch.save(root/'policy_record.json',dict(recorded=True, native_steps=80,
                       termination='policy_stop', mjb_sha256='model'))
            task = dict(native_steps=80, incomplete=False, passed=False, failure=None,
                        checks=dict(linked_measurement=False))
            report = dict(steps=80, device_updates=80, source_sha256=batch.sha(archive),
                          native_replay_exact=True, physical=dict(task_outcome=task, reference_demo=dict(passed=True)))
            batch.save(root/'result.json',report)
            with patch.object(batch,'run') as run, patch.object(batch,'replay') as replay:
                result = batch.episode(root,root,None,config)
                self.assertTrue(result['scored'])
                self.assertEqual(result['failure'],'linked_measurement')
                self.assertFalse(result['passed'])
                run.assert_not_called()
                replay.assert_not_called()
            task.update(passed=True,checks=dict(linked_measurement=True))
            report['physical'].pop('reference_demo')
            self.assertTrue(batch.score(report,batch.sha(archive),80)['passed'])
            with self.assertRaises(ValueError):
                batch.episode(root,root,None,dict(config,steps=240))
            (root/'main.py').write_text('# changed')
            with self.assertRaises(ValueError):
                batch.episode(root,root,None,config)

    def test_existing_interrupted_directory_is_not_restarted(self):
        with TemporaryDirectory() as tmp, patch.object(batch,'run') as run:
            with self.assertRaisesRegex(ValueError, 'Interrupted recording'):
                batch.episode(Path(tmp),None,None,None)
            run.assert_not_called()


class CacheTest(unittest.TestCase):
    def test_private_default_and_mounts(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = (base/'episode',base/'policy',base/'public')
            self.assertEqual(host.private_cache(*paths),base/'native_models')
            for mount in paths[1:]:
                with self.assertRaises(ValueError):
                    host.private_cache(*paths,model_cache=mount/'models')

    def test_custom_cache_printed_for_replay(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cache = root/'shared models'
            argv = ['run_ftir_policy.py',str(root),'policy','public','--budget-s','1',
                    '--model-cache',str(cache)]
            output = io.StringIO()
            with patch.object(host,'run') as run, patch('sys.argv',argv), patch('sys.stdout',output):
                run.return_value = dict(recorded=True,task_scored=False,model_cache=str(cache))
                host.main()
            self.assertEqual(run.call_args.kwargs['model_cache'],cache)
            self.assertEqual(shlex.split(output.getvalue())[-2:],['--model-cache',str(cache)])
            self.assertFalse(json.loads((root/'policy_record.json').read_text())['task_scored'])


class HostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reverse the motor order relative to the encoder declarations.
        links = ''.join(f'<body><joint name="j{i}"/><geom type="sphere" size=".01"/></body>'
                        for i in range(43))
        sensors = ''.join(f'<jointpos joint="j{i}" name="j{i}_encoder"/>'
                          f'<jointvel joint="j{i}" name="j{i}_velocity"/>' for i in range(43))
        motors = ''.join(f'<motor name="a{i}" joint="j{i}" ctrlrange="-2 2"/>'
                         for i in reversed(range(43)))
        cls.xml = f"""<mujoco>
          <worldbody><body name="pelvis"><site name="imu"/>{links}</body>
            <body name="vacuum_pen_lip"><geom type="sphere" size=".001"/></body></worldbody>
          <actuator><adhesion name="vacuum_pen_suction" body="vacuum_pen_lip" gain=".08" ctrlrange="0 1"/>
            {motors}</actuator>
          <sensor>{sensors}<framequat objtype="site" objname="imu" name="imu_orientation"/>
            <gyro site="imu" name="imu_angular_velocity"/></sensor>
        </mujoco>"""
        m = mujoco.MjModel.from_xml_string(cls.xml)
        cls.sensors = host.Sensors(m)
        cls.d = mujoco.MjData(m)
        for i in range(43):
            cls.d.sensor(f'j{i}_encoder').data[0] = i
            cls.d.sensor(f'j{i}_velocity').data[0] = -i

    def setUp(self):
        self.camera = Mock()
        self.camera.read.return_value = dict(head_rgb=np.zeros((2,2,3),np.uint8),
                                             head_depth=np.ones((2,2),np.float32))

    def test_relocated_policy_inputs_use_only_referenced_assets(self):
        import xml.etree.ElementTree as ET
        from package_manipulation_scene import export_policy_inputs,sha
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/'source'
            public=source/'actor_bundle/model'
            (public/'meshes').mkdir(parents=True)
            mesh=public/'meshes/test.obj'
            mesh.write_bytes(b'v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 3 2\nf 1 2 4\nf 2 3 4\nf 3 1 4\n')
            (public/'meshes/unused.obj').write_bytes(b'unreferenced')
            plant=ET.fromstring(self.xml)
            base=plant.find("worldbody/body[@name='pelvis']")
            ET.SubElement(base,'freejoint')
            ET.SubElement(base,'geom',size='.01')
            ET.SubElement(plant,'option',timestep='.0000125')
            private_mesh=source/'original.obj'
            private_mesh.write_bytes(mesh.read_bytes())
            item=ET.SubElement(ET.SubElement(plant,'asset'),'mesh',file=private_mesh.as_posix())
            ET.ElementTree(plant).write(source/'world.xml')
            m=mujoco.MjModel.from_xml_path(str(source/'world.xml'))
            item.set('file',mesh.name)
            ET.SubElement(plant,'compiler',meshdir='meshes')
            plant.find('actuator').remove(plant.find('actuator/adhesion'))
            plant.find('worldbody').remove(plant.find("worldbody/body[@name='vacuum_pen_lip']"))
            ET.ElementTree(plant).write(public/'world.xml')
            def save(name,**values):
                (source/name).write_bytes(json.dumps(values).encode())
            save('actor_isolation.json',passed=True,source_model_sha256='public',
                 bundled_model_sha256=sha(public/'world.xml'),
                 input_files=[dict(path='actor_bundle/model/meshes/test.obj',sha256=sha(mesh))])
            save('laboratory_import.json',parts=[])
            save('contract.json',model_sha256=sha(source/'world.xml'),
                 public_static_equipment_map=dict(public_model_sha256='public',live_object_state_available=False),
                 laboratory_import_sha256=sha(source/'laboratory_import.json'),
                 initial_qpos=m.qpos0.tolist(),initial_qvel=[0.]*m.nv)
            save('prepared_setup_review.json',setup={})
            save('instrument.json',world_sha256='separate',prepared_setup_review_sha256=sha(source/'prepared_setup_review.json'))
            out=Path(tmp)/'output'
            report=export_policy_inputs(source,out,public,source/'instrument.json')
            source.rename(Path(tmp)/'removed-inputs')
            self.assertEqual(report['unique_asset_files'],1)
            self.assertNotIn('actor_bundle/model/meshes/unused.obj',report['files'])
            self.assertEqual(report['replay_options'],['--instrument-contract','placement/stage78/contract.json'])
            self.assertEqual(sha(out/report['replay_options'][1]),report['source_instrument_sha256'])
            c=json.loads((out/'contract.json').read_bytes())
            self.assertEqual(c['model_sha256'],sha(out/'world.xml'))
            relocated=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
            self.assertEqual(relocated.mesh(0).name,'original')
            sensors=host.Sensors(relocated)
            actor=Path(tmp)/'policy'
            actor.mkdir()
            (actor/'main.py').touch()
            with patch.object(host,'namespace_prefix',return_value=[]):
                host.actor_command(actor,out/report['public_model'],c,sensors)

    def test_public_fields_and_capture_clock(self):
        packet = self.sensors.packet(self.d,self.camera,0)
        self.assertEqual(set(packet),{'time_s','joint_position','joint_velocity','imu_quaternion',
                                     'imu_gyro','head_rgb','head_depth','metadata'})
        self.assertEqual(packet['metadata']['motor_actuator_names'][0],'a42')
        self.assertEqual(packet['metadata']['sensor_joint_names'][0],'j42')
        for key,sign in [('joint_position',1),('joint_velocity',-1)]:
            a = packet[key]
            self.assertEqual(a['shape'],[43])
            values = np.frombuffer(base64.b64decode(a['data']),dtype=a['dtype'])
            np.testing.assert_array_equal(values,sign*np.arange(42,-1,-1))
        p = self.sensors.packet(self.d,self.camera,199)
        self.assertIsNone(p['head_rgb'])
        self.assertIsNone(p['head_depth'])
        self.assertNotIn('metadata',p)
        self.assertIsNotNone(self.sensors.packet(self.d,self.camera,200)['head_depth'])
        self.assertEqual(self.camera.read.call_count,2)

    def test_commands(self):
        ok = dict(torque=[0.]*43,done=False)
        for bad in (dict(ok,done=1),dict(ok,suction=True),dict(ok,torque=[0]*44),
                    *(dict(ok,torque=[x]*43) for x in (True,2.01,float('nan')))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.sensors.command(bad)

    @patch('run_ftir_policy.exchange')
    def test_done_after_command_and_host_budget(self,exchange):
        for done,n,reason in [(False,3,'budget_exhausted'),(True,1,'policy_stop')]:
            recorder = SimpleNamespace(data=self.d,policy_step=Mock(),capture=Mock())
            exchange.return_value = dict(torque=[.1]*43,done=done)
            self.assertEqual(host.drive(None,recorder,self.sensors,self.camera,3,1.),reason)
            self.assertEqual(recorder.policy_step.call_count,n)
            recorder.capture.assert_called_once_with(None,'head_rgbd')


if __name__=='__main__':
    unittest.main()
