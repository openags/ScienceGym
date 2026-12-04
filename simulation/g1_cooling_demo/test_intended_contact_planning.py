"""A target-cap exception must not disable other finger or housing checks."""
import unittest

import mujoco
import numpy as np
import trimesh

from source_proximity import SourceClearance
from dex3_ftir_planning import split_target_cap


class IntendedContactPlanning(unittest.TestCase):
    def setUp(self):
        self.model=mujoco.MjModel.from_xml_string('''<mujoco><worldbody>
          <body name="index"><joint name="index_x" type="slide" axis="1 0 0"/>
            <geom type="box" size=".01 .01 .01" mass=".1"/></body>
          <body name="middle"><joint name="middle_x" type="slide" axis="1 0 0"/>
            <geom type="box" size=".01 .01 .01" mass=".1"/></body>
        </worldbody></mujoco>''')
        self.data=mujoco.MjData(self.model)
        self.body_meshes={n:trimesh.creation.box([.02,.02,.02]) for n in ['index','middle']}
        self.env_meshes={n:trimesh.creation.box([.02,.02,.002]) for n in ['cap','housing']}
        self.robot=trimesh.collision.CollisionManager();self.environment=trimesh.collision.CollisionManager()
        for name,mesh in self.body_meshes.items():self.robot.add_object(name,mesh)
        for name,mesh in self.env_meshes.items():
            transform=np.eye(4);transform[0,3]=.2 if name=='housing' else 0.
            self.environment.add_object(name,mesh,transform)
        self.clearance=SourceClearance(self.model,self.data,self.robot,self.body_meshes,
            self.environment,self.env_meshes,[0,1],set(),check_fixed_environment=False,
            allowed_environment_pairs=[('index','cap')])

    def query(self,index,middle,contact=True):
        self.data.qpos[:]=[index,middle];mujoco.mj_kinematics(self.model,self.data)
        return self.clearance.check(.002,allow_intended_contacts=contact)

    def test_only_selected_finger_can_contact_cap(self):
        self.assertTrue(self.query(0.,1.)['clear'])
        rejected=self.query(1.,0.)
        self.assertFalse(rejected['clear']);self.assertEqual(rejected['parts'],['middle','cap'])

    def test_selected_finger_still_checks_other_device_surface(self):
        rejected=self.query(.2,1.)
        self.assertFalse(rejected['clear']);self.assertEqual(rejected['parts'],['index','housing'])

    def test_self_collisions_remain_checked(self):
        rejected=self.query(1.,1.)
        self.assertFalse(rejected['clear']);self.assertEqual(rejected['kind'],'self_contact')

    def test_approach_cannot_use_contact_exception(self):
        self.assertFalse(self.query(0.,1.,contact=False)['clear'])

    def test_larger_pair_margin_is_included_in_broad_phase(self):
        self.assertTrue(self.query(.224,1.,contact=False)['clear'])
        rejected=self.clearance.check(.002,environment_margins={('index','housing'):.006})
        self.assertFalse(rejected['clear']);self.assertEqual(rejected['parts'],['index','housing'])

    def test_larger_margin_does_not_expand_other_interfaces(self):
        self.assertTrue(self.query(.024,1.,contact=False)['clear'])
        self.assertTrue(self.clearance.check(.002,
            environment_margins={('index','housing'):.006})['clear'])


class TargetCapPartition(unittest.TestCase):
    def test_triangle_partition_retains_surface_and_bounded_contact_region(self):
        original=trimesh.Trimesh(vertices=[[-.02,-.02,0],[.02,-.02,0],[.02,.02,0],[-.02,.02,0]],
            faces=[[0,1,2],[0,2,3]],process=False)
        rest,cap=split_target_cap(original,np.zeros(3),np.array([0.,0.,1.]),np.array([1.,0.,0.]))
        self.assertIsNotNone(cap)
        self.assertAlmostEqual(rest.area+cap.area,original.area,places=12)
        self.assertGreater(cap.area,.0001)
        self.assertLessEqual(np.linalg.norm(cap.vertices[:,:2],axis=1).max(),.006+1e-12)
        self.assertLess(abs(cap.vertices[:,2]).max(),1e-12)
        # Outside triangles must not cover the centre of the allowed cap.
        self.assertGreater(np.linalg.norm(rest.triangles_center[:,:2],axis=1).min(),.0059)


if __name__=='__main__':unittest.main()
