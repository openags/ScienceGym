"""Lateral route entries must not widen the stance before the second step."""
from types import SimpleNamespace
import unittest

import numpy as np

from quasistatic_station_route import QuasistaticStationRoute
from quasistatic_walking import QuasistaticWalker


class LateralOrder(unittest.TestCase):
    def test_first_step_keeps_feet_within_original_width_at_all_headings(self):
        for heading in np.linspace(-np.pi, np.pi, 9):
            for direction in [-1., 1.]:
                for previous_swing in [0, 1]:
                    c,s=np.cos(heading),np.sin(heading)
                    R=np.array([[c,-s],[s,c]])
                    feet=np.array([[0.,.12,0.],[0.,-.12,0.]])
                    feet[:,:2]=feet[:,:2]@R.T
                    actor=QuasistaticStationRoute.__new__(QuasistaticStationRoute)
                    actor.balance=SimpleNamespace(foot_positions=feet.copy(),com_target=np.array([0.,0.,.7]))
                    actor.goal=R@np.array([0.,direction*.15])
                    actor.foot_offsets=feet[:,:2].copy()
                    actor.initial_separation=feet[0,:2]-feet[1,:2]
                    actor.swing=previous_swing;actor.steps=0;actor.events=[];actor.step_length=.06
                    actor.select_walking_swing()
                    QuasistaticWalker.begin_step(actor,0.)
                    landed=feet.copy();landed[actor.swing]=actor.swing_to
                    self.assertLess(np.linalg.norm(landed[0,:2]-landed[1,:2]),.24)
                    self.assertGreater(np.linalg.norm(landed[0,:2]-landed[1,:2]),.15)
                    self.assertAlmostEqual(np.linalg.norm(actor.swing_to-actor.swing_from),.06)

    def test_forward_motion_retains_alternation(self):
        actor=QuasistaticStationRoute.__new__(QuasistaticStationRoute)
        actor.balance=SimpleNamespace(foot_positions=np.array([[0.,.12,0.],[0.,-.12,0.]]))
        actor.goal=np.array([.15,0.]);actor.swing=1
        actor.select_walking_swing()
        self.assertEqual(actor.swing,1)


if __name__=='__main__':
    unittest.main()
