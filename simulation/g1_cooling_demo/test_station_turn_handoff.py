"""Turning after an odd number of walking steps must start a fresh foot pair."""
from types import SimpleNamespace
import unittest

import numpy as np

from quasistatic_turning import QuasistaticTurner


class TurnHandoff(unittest.TestCase):
    def controller(self, preceding_steps, angle):
        actor = QuasistaticTurner.__new__(QuasistaticTurner)
        actor.balance = SimpleNamespace(
            foot_positions=np.array([[0., .12, 0.], [0., -.12, 0.]]),
            foot_rotations=np.array([np.eye(3), np.eye(3)]),
            com_target=np.array([0., 0., .7]))
        actor.d = SimpleNamespace(body=lambda _: SimpleNamespace(xmat=np.eye(3)))
        actor.turn_initialized = False
        actor.relative_yaw = angle
        actor.maximum_step_yaw = .15
        actor.step_length = .06
        actor.steps = preceding_steps
        actor.swing = preceding_steps % 2
        actor.phase = 'parked'
        actor.events = []
        actor.before_control(0.)
        return actor

    def test_each_turn_completes_both_feet_independent_of_prior_step_parity(self):
        for count in [0, 1, 7, 8]:
            for angle in [-.3, .3]:
                with self.subTest(preceding_steps=count, angle=angle):
                    actor = self.controller(count, angle)
                    for step in range(4):
                        actor.begin_step(float(step))
                        self.assertEqual(actor.phase, 'shift')
                        self.assertLessEqual(np.linalg.norm(actor.swing_to-actor.swing_from), .06)
                        actor.balance.foot_positions[actor.swing] = actor.swing_to
                        actor.steps += 1
                        actor.swing = 1-actor.swing
                    actor.begin_step(4.)
                    self.assertEqual(actor.phase, 'recenter')
                    self.assertAlmostEqual(actor.cycle_heading, angle)
                    expected = np.array([[0., .12, 0.], [0., -.12, 0.]])
                    c, s = np.cos(angle), np.sin(angle)
                    expected[:, :2] = expected[:, :2] @ np.array([[c, s], [-s, c]])
                    np.testing.assert_allclose(actor.balance.foot_positions, expected, atol=1e-12)

    def test_next_turn_resets_its_step_origin(self):
        actor = self.controller(7, .3)
        actor.steps = 13
        actor.turn_initialized = False
        actor.relative_yaw = -.15
        actor.before_control(10.)
        actor.begin_step(10.)
        self.assertEqual(actor.turn_started_steps, 13)
        self.assertAlmostEqual(actor.cycle_heading, -.15)
        self.assertEqual(actor.phase, 'shift')


if __name__ == '__main__':
    unittest.main()
