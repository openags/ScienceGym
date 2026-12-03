"""Runtime rim observation from RGB-D and an estimated public robot state.

No plant model, object pose, contact label or evaluator result is accepted.
Distal fits remain uncertainty-bearing hypotheses, not contact qualification.
"""
import numpy as np

from distal_tweezer_observation import DistalTweezerObservation
from held_tool_observation import HeldToolObservation
from optical_coupon_observation import detect as detect_coupon
from robot_source_meshes import robot_source_meshes


def frame(position, rotation):
    result=np.eye(4)
    result[:3,3]=position
    result[:3,:3]=np.asarray(rotation).reshape(3,3)
    return result


class RetainedRimObservation:
    def __init__(self, model, prior, tool_scene, worktop_geom):
        if any(model.body(b).name in {'tweezer','optical_witness_white'}
               for b in range(model.nbody)):
            raise ValueError('Rim observation requires the public robot/static-map model')
        self.m=model
        self.robot_sources=robot_source_meshes(model,visual_groups=(1,2))
        self.tool=HeldToolObservation(tool_scene.to_geometry(),self.robot_sources)
        self.distal=DistalTweezerObservation(tool_scene)
        self.tool_from_wrist=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])
        self.worktop_id=model.geom(worktop_geom).id
        if model.body(model.geom_bodyid[self.worktop_id]).name!='lab_architecture':
            raise ValueError('The declared search region must be a public static worktop')

    def detect(self, own, head_rgb, head_depth, *, robust_depth_edges=False):
        rgb=np.asarray(head_rgb);depth=np.asarray(head_depth)
        if depth.shape not in {(480,640),(720,1280)} or rgb.shape!=(*depth.shape,3):
            raise ValueError('Expected a declared native RGB-D mode with matching dimensions')
        if rgb.dtype!=np.uint8 or not np.isfinite(depth).all():
            raise ValueError('Invalid RGB-D payload')
        m=self.m
        wrist=own.site('right_wrist_reference')
        wrist_frame=frame(wrist.xpos,wrist.xmat)
        expected=wrist_frame@np.linalg.inv(self.tool_from_wrist)
        poses={name:frame(own.body(name).xpos,own.body(name).xmat) for name in self.robot_sources}
        cid=m.camera('head_depth').id;rid=m.camera('head_rgb').id
        depth_frame=frame(own.cam_xpos[cid],own.cam_xmat[cid])
        rgb_frame=frame(own.cam_xpos[rid],own.cam_xmat[rid])
        observation,points,pixels=self.tool.detect(depth,depth_frame,float(m.cam_fovy[cid]),expected,poses)
        distal=self.distal.detect(points,expected,depth=depth,
            world_from_camera=depth_frame,fovy=float(m.cam_fovy[cid]))
        g=self.worktop_id;mid=int(m.geom_dataid[g])
        vertices=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
        vertices=vertices@own.geom_xmat[g].reshape(3,3).T+own.geom_xpos[g]
        lo,hi=vertices.min(0),vertices.max(0)
        lo[2]=hi[2]+.0005;hi[2]+=.18;lo[:2]-=.025;hi[:2]+=.025
        camera_args=(depth,depth_frame,rgb_frame,float(m.cam_fovy[cid]),float(m.cam_fovy[rid]),[lo,hi])
        specimen=detect_coupon(rgb,*camera_args,robust_depth_edges=robust_depth_edges)
        return dict(observation=observation,distal_observation=distal,specimen_observation=specimen,
            sensed_wrist_frame=wrist_frame.tolist(),nominal_cad_frame=expected.tolist(),
            native_object_state_input=False,contact_precision_qualified=False),points,pixels,camera_args
