"""Navigation transition checks; these do not qualify physical locomotion."""
from pathlib import Path
import unittest

import mujoco
import numpy as np

from groot_carry_navigation import CarryNavigation


class CarryNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=mujoco.MjModel.from_xml_path(str(Path(__file__).parent/'runs/dex3_tool_stroke_16/controller_model/world.xml'))

    def navigation(self,heading=0.,offset=(-.4,0.)):
        return CarryNavigation(self.model,mujoco.MjData(self.model),[0.,0.],[1.,0.,0.,0.],
            [dict(goal_in_initial_heading_m=list(offset),heading_offset_rad=heading,timeout_s=30.)])

    def test_backward_goal_is_not_already_reached(self):
        nav=self.navigation()
        command=nav.advance(2.,np.zeros(2),0.,np.zeros(2))
        self.assertLess(command[0],0.)
        self.assertFalse(nav.finished)
        self.assertEqual(nav.phase,'translate')

    def test_turn_precedes_translation(self):
        nav=self.navigation(heading=np.pi/2,offset=(0.,.4))
        command=nav.advance(2.,np.zeros(2),0.,np.zeros(2))
        np.testing.assert_array_equal(command[:2],[0.,0.])
        self.assertGreater(command[2],0.)
        command=nav.advance(3.,np.zeros(2),np.pi/2,np.zeros(2))
        self.assertGreater(command[0],0.)

    def test_arrival_requires_settling_and_stability(self):
        nav=self.navigation()
        nav.advance(2.,np.array([-.4,0.]),0.,np.ones(2))
        nav.advance(5.,np.array([-.4,0.]),0.,np.ones(2))
        self.assertFalse(nav.finished)
        nav.advance(6.,np.array([-.4,0.]),0.,np.zeros(2))
        self.assertFalse(nav.finished)
        nav.advance(7.,np.array([-.4,0.]),0.,np.zeros(2))
        self.assertTrue(nav.finished)
        self.assertFalse(nav.events[0]['precise_manipulation_arrival_credited'])

    def test_heading_drift_during_settling_is_corrected(self):
        nav=self.navigation()
        nav.advance(2.,np.array([-.4,0.]),0.,np.zeros(2))
        command=nav.advance(3.,np.array([-.4,0.]),.08,np.zeros(2))
        self.assertLess(command[2],-.05)
        self.assertFalse(nav.finished)

    def test_no_progress_times_out(self):
        nav=self.navigation()
        nav.advance(2.,np.zeros(2),0.,np.zeros(2))
        with self.assertRaisesRegex(RuntimeError,'timed out'):
            nav.advance(33.,np.zeros(2),0.,np.zeros(2))

    def test_overshoot_is_corrected(self):
        nav=self.navigation()
        nav.advance(2.,np.zeros(2),0.,np.zeros(2))
        command=nav.advance(4.,np.array([-.6,0.]),0.,np.zeros(2))
        self.assertGreater(command[0],0.)

    def test_nonfinite_request_rejected(self):
        with self.assertRaises(ValueError):self.navigation(offset=(float('nan'),0.))

    def test_requested_heading_gain_reaches_route_controller(self):
        nav=self.navigation();nav.heading_gain=3.6
        command=nav.advance(2.,np.zeros(2),.04,np.zeros(2))
        self.assertAlmostEqual(command[2],-.144)

    def test_bias_integral_is_bounded_and_retained_near_heading(self):
        nav=self.navigation();nav.heading_integral_gain=.5
        for time in np.arange(2.,8.,.001):
            command=nav.advance(float(time),np.zeros(2),.04,np.zeros(2))
            self.assertLessEqual(abs(command[2]),.2)
        command=nav.advance(8.,np.zeros(2),0.,np.zeros(2))
        self.assertLess(command[2],-.05)
        self.assertGreaterEqual(nav.heading_integral,-.15)

    def test_parking_corrects_lateral_drift_without_granting_arrival(self):
        nav=self.navigation();nav.settle_position_feedback=True
        nav.advance(2.,np.array([-.4,0.]),0.,np.zeros(2))
        command=nav.advance(2.1,np.array([-.4,-.02]),0.,np.array([0.,-.08]))
        self.assertGreater(command[1],0.)
        self.assertLessEqual(np.linalg.norm(command[:2]),.05)
        self.assertFalse(nav.finished)

    def test_settling_can_enter_upstream_balance_mode(self):
        nav=self.navigation();nav.settle_position_feedback=True
        nav.heading_integral_gain=.5;nav.heading_integral=.1
        command=nav.advance(2.,np.array([-.4,-.02]),0.,np.zeros(2))
        self.assertEqual(command[2],0.)
        self.assertLess(np.linalg.norm(command),.05)
        self.assertFalse(nav.finished)


if __name__=='__main__':unittest.main()
