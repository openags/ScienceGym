"""Registration must follow observations and reject hidden-state payloads."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
from scipy.spatial.transform import Rotation

from ftir_exterior_prior import LABELS, register


class ExteriorRegistration(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'prior.npz'
        self.keys=np.array([[.049*i,0.,0.] for i in range(4)])
        self.vertices=np.array([[0.,-.2,-.1],[.2,-.2,-.1],[0.,-.1,.2]])
        self.fields=dict(keys=self.keys,normal=np.array([0.,0.,1.]))
        for i in range(2):
            self.fields['housing_'+str(i)+'_vertices']=self.vertices.copy()
            self.fields['housing_'+str(i)+'_faces']=np.array([[0,1,2]])
        np.savez(self.path,**self.fields)
        self.rotation=Rotation.from_euler('xyz',[.4,-.2,.7]).as_matrix();self.translation=np.array([2.,3.,1.])
        observed=self.keys@self.rotation.T+self.translation
        self.detection=dict(buttons={n:q.tolist() for n,q in zip(LABELS,observed)},
            outward_normal=(self.rotation@np.array([0.,0.,1.])).tolist())

    def test_unposed_mesh_follows_observed_rotation_and_translation(self):
        meshes,review=register(self.path,self.detection)
        np.testing.assert_allclose(meshes['registered_exterior_0'].vertices,
            self.vertices@self.rotation.T+self.translation,atol=1e-12)
        self.assertLess(review['maximum_landmark_residual_m'],1e-12)

    def test_inconsistent_landmarks_are_rejected(self):
        point=np.array(self.detection['buttons'][LABELS[1]])+self.rotation@np.array([0.,.004,0.])
        self.detection['buttons'][LABELS[1]]=point.tolist()
        with self.assertRaises(ValueError):register(self.path,self.detection)

    def test_hidden_pose_payload_is_rejected(self):
        np.savez(self.path,**self.fields,world_pose=self.translation)
        with self.assertRaises(ValueError):register(self.path,self.detection)


if __name__=='__main__':unittest.main()
