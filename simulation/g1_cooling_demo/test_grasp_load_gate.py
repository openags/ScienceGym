"""Regression: lift gating must follow the declared tool force and dwell."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from grasp_gated_rim_return import GraspGatedRimReturn
from load_gated_rim_return import LoadGatedRimReturn
from retained_grip_feedback import closing_force_target


class LoadGateTest(unittest.TestCase):
    def actor(self,thumb):
        actor=GraspGatedRimReturn.__new__(GraspGatedRimReturn)
        force=thumb*np.array([1.,.45,.55])
        actor.grip_feedback=SimpleNamespace(force_proxy=force.copy(),closed_force_target=force.copy())
        actor.release_events=[];actor.grasp_events=[];actor.lift_time=None;actor.grasp_stable_since=None
        return actor

    @patch.object(LoadGatedRimReturn,'torque',return_value=np.zeros(43))
    def test_declared_force_with_real_sensor_dwell(self,_):
        for thumb in [3.3,2.9,1.85]:
            with self.subTest(thumb=thumb):
                actor=self.actor(thumb)
                for t in [16.9,17.,17.299]:actor.torque({'time_s':t})
                self.assertIsNone(actor.lift_time)
                actor.torque({'time_s':17.3})
                self.assertAlmostEqual(actor.lift_time,17.301)
                self.assertEqual(len(actor.grasp_events),1)
                np.testing.assert_array_equal(actor.grasp_events[0]['target_force_proxy_n'],actor.grip_feedback.closed_force_target)

    @patch.object(LoadGatedRimReturn,'torque',return_value=np.zeros(43))
    def test_wrong_legacy_load_does_not_qualify_new_tool(self,_):
        actor=self.actor(1.85);actor.grip_feedback.force_proxy=3.3*np.array([1.,.45,.55])
        for t in [17.,18.,24.9]:actor.torque({'time_s':t})
        self.assertIsNone(actor.lift_time)
        with self.assertRaisesRegex(RuntimeError,'Closing load did not converge'):
            actor.torque({'time_s':25.01})

    @patch.object(LoadGatedRimReturn,'torque',return_value=np.zeros(43))
    def test_load_excursion_restarts_dwell(self,_):
        actor=self.actor(2.9);actor.torque({'time_s':17.})
        actor.grip_feedback.force_proxy[0]+=.1;actor.torque({'time_s':17.2})
        actor.grip_feedback.force_proxy[0]-=.1;actor.torque({'time_s':17.3})
        actor.torque({'time_s':17.59});self.assertIsNone(actor.lift_time)
        actor.torque({'time_s':17.6});self.assertAlmostEqual(actor.lift_time,17.601)


class DeclaredGripProfileTest(unittest.TestCase):
    def setUp(self):
        self.prior=dict(tool_shape_sha256='a'*64,hold_force_proxy_n=[.9,.45,.45],
            retained_grip_profile=dict(tool_shape_sha256='a'*64,closed_force_target_n=[1.85,.8325,1.0175],
                source_tool_contract_sha256='b'*64,source_stroke_review_sha256='c'*64))

    def test_declared_profile_and_legacy_default(self):
        np.testing.assert_allclose(closing_force_target(self.prior,1.85),[1.85,.8325,1.0175],rtol=0.,atol=1e-12)
        np.testing.assert_array_equal(closing_force_target({},3.3),[3.3,1.485,1.815])

    def test_profile_cannot_cross_tool_identity(self):
        self.prior['tool_shape_sha256']='d'*64
        with self.assertRaisesRegex(ValueError,'different tool'):closing_force_target(self.prior,1.85)

    def test_load_cannot_silently_change_or_be_nan(self):
        for target in [1.86,float('nan'),float('inf')]:
            with self.subTest(target=target),self.assertRaises(ValueError):closing_force_target(self.prior,target)
        with self.assertRaises(ValueError):closing_force_target({},1.85)

    def test_invalid_finger_ratio_rejected(self):
        self.prior['retained_grip_profile']['closed_force_target_n'][1]=1.
        with self.assertRaisesRegex(ValueError,'finger ratios'):closing_force_target(self.prior,1.85)

    def test_missing_evidence_hash_rejected(self):
        self.prior['retained_grip_profile']['source_stroke_review_sha256']=''
        with self.assertRaisesRegex(ValueError,'evidence hashes'):closing_force_target(self.prior,1.85)


if __name__=='__main__':unittest.main()
