"""Regression for passing a live own-model position view at a skill handoff."""
import unittest

import mujoco
import numpy as np

from quasistatic_walking import StanceEstimate,QuasistaticWalker


class StationAnchorTest(unittest.TestCase):
    def setUp(self):
        self.m=mujoco.MjModel.from_xml_string('''<mujoco><worldbody>
          <body name="pelvis"><freejoint/><geom type="box" size=".1 .1 .1" mass="10"/>
            <site name="left_sole" pos="0 .1 -.8"/>
            <site name="right_sole" pos="0 -.1 -.8"/>
          </body></worldbody></mujoco>''')
        self.d=mujoco.MjData(self.m);self.d.qpos[:3]=[5.93,-5.25,.8];mujoco.mj_forward(self.m,self.d)

    def test_first_encoder_packet_keeps_station_when_prior_is_qpos_view(self):
        estimator=StanceEstimate(self.m,self.d,self.d.qpos[:2])
        packet=dict(time_s=0.,joint_position=np.empty(0),joint_velocity=np.empty(0),
            imu_quaternion=np.array([1.,0.,0.,0.]),imu_gyro=np.zeros(3),depth=None)
        np.testing.assert_allclose(estimator.update(packet),[5.93,-5.25,.8],atol=1e-12)
        packet['time_s']=.001
        np.testing.assert_allclose(estimator.update(packet),[5.93,-5.25,.8],atol=1e-12)

    def test_target_does_not_follow_changes_to_callers_buffer(self):
        goal=np.array([5.81,-5.25]);walker=QuasistaticWalker(self.m,self.d,self.d.qpos[:2],goal)
        goal[:]=0.;self.d.qpos[:2]=0.
        np.testing.assert_array_equal(walker.goal,[5.81,-5.25])
        np.testing.assert_array_equal(walker.estimate.initial_xy,[5.93,-5.25])


if __name__=='__main__':unittest.main()
