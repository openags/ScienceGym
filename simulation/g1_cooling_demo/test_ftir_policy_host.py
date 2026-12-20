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
        m = mujoco.MjModel.from_xml_string(f"""<mujoco>
          <worldbody><body name="pelvis"><site name="imu"/>{links}</body>
            <body name="vacuum_pen_lip"><geom type="sphere" size=".001"/></body></worldbody>
          <actuator><adhesion name="vacuum_pen_suction" body="vacuum_pen_lip" gain=".08" ctrlrange="0 1"/>
            {motors}</actuator>
          <sensor>{sensors}<framequat objtype="site" objname="imu" name="imu_orientation"/>
            <gyro site="imu" name="imu_angular_velocity"/></sensor>
        </mujoco>""")
        cls.sensors = host.Sensors(m)
        cls.d = mujoco.MjData(m)
        for i in range(43):
            cls.d.sensor(f'j{i}_encoder').data[0] = i
            cls.d.sensor(f'j{i}_velocity').data[0] = -i

    def setUp(self):
        self.camera = Mock()
        self.camera.read.return_value = dict(head_rgb=np.zeros((2,2,3),np.uint8),
                                             head_depth=np.ones((2,2),np.float32))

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
