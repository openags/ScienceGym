"""Observe a copper coupon from native RGB-D and a public own-state estimate."""
import numpy as np

from optical_coupon_observation import detect


def camera_arguments(model, own, depth, worktop_geom):
    cid=model.camera('head_depth').id;rid=model.camera('head_rgb').id
    def frame(i):
        value=np.eye(4);value[:3,3]=own.cam_xpos[i];value[:3,:3]=own.cam_xmat[i].reshape(3,3)
        return value
    g=model.geom(worktop_geom).id
    if model.body(model.geom_bodyid[g]).name!='lab_architecture':
        raise ValueError('Coupon search region must be a public architectural worktop')
    mid=int(model.geom_dataid[g])
    vertices=model.mesh_vert[model.mesh_vertadr[mid]:model.mesh_vertadr[mid]+model.mesh_vertnum[mid]]
    vertices=vertices@own.geom_xmat[g].reshape(3,3).T+own.geom_xpos[g]
    lo,hi=vertices.min(0),vertices.max(0)
    lo[2]=hi[2]+.0005;hi[2]+=.18;lo[:2]-=.025;hi[:2]+=.025
    return depth,frame(cid),frame(rid),float(model.cam_fovy[cid]),float(model.cam_fovy[rid]),[lo,hi]


def observe(model, own, rgb, depth, worktop_geom):
    if any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody)):
        raise ValueError('Coupon observation requires the public robot/static-map model')
    if np.asarray(depth).shape not in {(480,640),(720,1280)} or np.asarray(rgb).shape!=(*np.asarray(depth).shape,3):
        raise ValueError('Expected a declared matching native RGB-D mode')
    return detect(rgb,*camera_arguments(model,own,depth,worktop_geom),robust_depth_edges=True)
