"""Regression checks for vent/release ordering; not physical tool qualification."""
import unittest

import mujoco
import numpy as np

from vacuum_pen_interface import VacuumValve


class NativeReleaseLayer(unittest.TestCase):
    def test_detection_gap_does_not_create_remote_support(self):
        # Protect the native semantics our external contact interface needs:
        # a close positive gap is detectable but carries no repulsive force.
        model=mujoco.MjModel.from_xml_string('''<mujoco><worldbody>
          <geom type="plane" size="1 1 .1"/>
          <body pos="0 0 .01005"><freejoint/>
            <geom type="sphere" size=".01" margin="0" gap=".0001"/>
          </body></worldbody></mujoco>''')
        data=mujoco.MjData(model);mujoco.mj_forward(model,data)
        self.assertEqual(data.ncon,1)
        self.assertAlmostEqual(data.contact[0].dist,.00005)
        self.assertEqual(data.contact[0].includemargin,0.)
        self.assertEqual(data.contact[0].efc_address,-1)
        self.assertTrue(np.all(data.qfrc_constraint==0.))
        data.qpos[2]-=.00006;mujoco.mj_forward(model,data)
        self.assertLess(data.contact[0].dist,0.)
        self.assertGreaterEqual(data.contact[0].efc_address,0)
        self.assertGreater(data.qfrc_constraint[2],0.)


class ValveOrdering(unittest.TestCase):
    def test_contact_alone_cannot_start_suction(self):
        valve=VacuumValve()
        self.assertEqual(valve.update(0.,True),0.)

    def test_release_in_air_does_not_arm_later_contact(self):
        valve=VacuumValve()
        self.assertEqual(valve.update(.002,False),0.)
        self.assertEqual(valve.update(0.,False),0.)
        self.assertEqual(valve.update(0.,True),0.)

    def test_press_contact_release_and_vented_withdrawal(self):
        valve=VacuumValve()
        self.assertEqual(valve.update(.002,False),0.)
        self.assertEqual(valve.update(.002,True),0.)
        self.assertEqual(valve.update(0.,True),1.)
        self.assertEqual(valve.update(.002,True),0.)
        self.assertEqual(valve.update(.002,False),0.)
        self.assertEqual(valve.update(0.,False),0.)

    def test_premature_release_reactivates_sealed_cup(self):
        valve=VacuumValve()
        valve.update(.002,True)
        valve.update(0.,True)
        valve.update(.002,True)
        self.assertEqual(valve.update(0.,True),1.)

    def test_lost_seal_requires_another_physical_press(self):
        valve=VacuumValve()
        valve.update(.002,True)
        valve.update(0.,True)
        self.assertEqual(valve.update(0.,False),0.)
        self.assertEqual(valve.update(0.,True),0.)

    def test_partial_release_does_not_chatter(self):
        valve=VacuumValve()
        valve.update(.002,True)
        self.assertEqual(valve.update(.001,True),0.)
        self.assertEqual(valve.update(.0004,True),1.)
        self.assertEqual(valve.update(.001,True),1.)


if __name__=='__main__':unittest.main()
