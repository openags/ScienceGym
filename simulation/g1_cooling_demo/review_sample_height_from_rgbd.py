"""Measure a visible coupon's height over a nearby plane using RGB-D only.

This offline diagnostic loads the public camera calibration, never plant
object poses, segmentation IDs or contacts. It does not establish gripping,
unsupported hold or temporal continuity. Relative height is independent of
the arbitrary common rigid camera-body pose used for this review.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from optical_coupon_observation import detect


def measure(model,rgb,depth):
    ids=[model.camera(n).id for n in ['head_depth','head_rgb']]
    if model.cam_bodyid[ids[0]]!=model.cam_bodyid[ids[1]]:raise ValueError('Expected a rigid RGB-D camera pair')
    if any(model.body(i).name in {'tweezer','optical_witness_white'} for i in range(model.nbody)):
        raise ValueError('Only public robot camera calibration may be loaded')
    data=mujoco.MjData(model);mujoco.mj_kinematics(model,data);mujoco.mj_camlight(model,data)
    transforms=[]
    for cid in ids:
        t=np.eye(4);t[:3,:3]=data.cam_xmat[cid].reshape(3,3);t[:3,3]=data.cam_xpos[cid];transforms.append(t)
    D,C=transforms
    observation=detect(rgb,depth,D,C,*model.cam_fovy[ids],
        [D[:3,3]-2.,D[:3,3]+2.],robust_depth_edges=True)
    if not observation['candidate_found']:return dict(measured=False,reason='coupon not independently visible',observation=observation)
    center=np.asarray(observation['candidate']['center_m']);normal=np.asarray(observation['candidate']['normal_toward_camera'])
    h,w=depth.shape;y,x=np.mgrid[:h,:w];f=h/(2*np.tan(np.deg2rad(model.cam_fovy[ids[0]]/2)))
    local=np.stack([(x+.5-w/2)*depth/f,-(y+.5-h/2)*depth/f,-depth],axis=-1)
    world=local@D[:3,:3].T+D[:3,3];delta=world-center;height=delta@normal
    radius=np.linalg.norm(delta-height[:,:,None]*normal,axis=-1)
    valid=np.isfinite(depth)&(depth>.05)&(depth<2.)&(radius>.016)&(radius<.065)&(height>-.04)&(height<.005)
    points=world[valid];rng=np.random.default_rng(118);best=None
    if len(points)>=200:
        for _ in range(256):
            a,b,c=points[rng.choice(len(points),3,replace=False)];n=np.cross(b-a,c-a);length=np.linalg.norm(n)
            if length<1e-10:continue
            n/=length
            if abs(n@normal)<np.cos(.15):continue
            mask=abs((points-a)@n)<.00025;count=int(mask.sum())
            if best is None or count>best[0]:best=count,mask
    if best is None or best[0]<200:
        return dict(measured=False,reason='nearby plane not resolved',observed_surrounding_points=len(points),observation=observation)
    selected=points[best[1]];origin=selected.mean(0);_,_,axes=np.linalg.svd(selected-origin,full_matrices=False)
    n=axes[2]
    if n@normal<0.:n=-n
    residual=float(np.quantile(abs((selected-origin)@n),.95))
    return dict(measured=residual<.0005,visible_rim_height_over_surrounding_plane_m=float((center-origin)@n),
        plane_points=len(selected),plane_residual_p95_m=residual,
        coupon_to_plane_normal_angle_rad=float(np.arccos(np.clip(normal@n,-1.,1.))),observation=observation,
        reference_plane_is_observed_not_assigned=True,support_contact_proven=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['public_model','frame','output']:p.add_argument(key,type=Path)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    m=mujoco.MjModel.from_xml_path(str(a.public_model))
    with np.load(a.frame) as z:result=measure(m,z['sample_head_rgb'],z['sample_head_depth'])
    report=dict(scope=__doc__,public_model_sha256=sha(a.public_model),frame_sha256=sha(a.frame),
        frame=str(a.frame.resolve()),source_sha256=sha(__file__),result=result,
        native_object_state_read=False,temporal_continuity_proven=False,robot_manipulation_qualified=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
