"""Screen a gravity-aligned carrying orientation using only public geometry.

The recorded controller estimate and nominal grasp propose a tilted tool heel
below the fingers, reducing its gravity moment. This moves a predictor only;
it neither changes the plant nor qualifies grasp stability or transport.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from evaluate_tool_actuation_recording import sha
from held_arm_planning import screen_paths


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','public_handoff','output']:p.add_argument(n,type=Path)
    p.add_argument('--tilt-degrees',type=float,default=75.)
    p.add_argument('--joint-space',action='store_true',
                   help='Find a clear joint route rather than imposing Cartesian intermediate rotations')
    a=p.parse_args();run=a.run.resolve();handoff=a.public_handoff.resolve();out=a.output.resolve()
    if not 0.<a.tilt_degrees<=90.:p.error('Tilt must be positive and at most 90 degrees')
    evidence=json.loads((handoff/'review.json').read_text());c=json.loads((run/'contract.json').read_text())
    assert sha(handoff/'public_handoff.npz')==evidence['public_handoff_sha256']
    assert sha(run/'controller_model/world.xml')==evidence['source_model_sha256']
    assert evidence['maximum_prefix_response_error']==0.
    prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    assert sha(run/'policy_source/tool_prior.json')==c['controller_prior_sha256']
    shape=run/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));d=mujoco.MjData(m)
    with np.load(handoff/'public_handoff.npz') as z:d.qpos[:]=z['estimated_qpos'];d.qvel[:]=z['estimated_qvel']
    mujoco.mj_forward(m,d);w=d.site('right_wrist_reference')
    R=w.xmat.reshape(3,3).copy();tool_R=R@np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3]
    alignment,_=Rotation.align_vectors(np.array([[0.,0.,-1.]]),tool_R[:,0][None])
    turn=alignment.as_rotvec();angle=np.linalg.norm(turn)
    turn*=min(1.,np.radians(a.tilt_degrees)/angle)
    final_R=Rotation.from_rotvec(turn).as_matrix()@R
    target=np.r_[w.xpos+[0.,0.,.05],Rotation.from_matrix(final_R).as_quat(scalar_first=True)]
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    out.mkdir(parents=True,exist_ok=False)
    sources={}
    for name in [Path(__file__).name,'held_arm_planning.py','ftir_hand.py']:
        path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());sources[name]=sha(out/name)
    print('screening_public_tilt',a.tilt_degrees,flush=True)
    paths,checks=screen_paths(m,d,prior,tool,target,heights=(0.,),joint_space=a.joint_space)
    for key,value in paths.items():np.save(out/('path_'+key+'.npy'),value)
    report=dict(scope=__doc__,source_contract_sha256=sha(run/'contract.json'),
        public_handoff_review_sha256=sha(handoff/'review.json'),source_sha256=sources,
        requested_tilt_degrees=a.tilt_degrees,joint_space=a.joint_space,target_wrist_pose=target.tolist(),
        proposed_tool_axis_z=float((Rotation.from_rotvec(turn).as_matrix()@tool_R[:,0])[2]),
        checks=checks,geometric_path_found=bool(paths),physical_execution=False,qualified_carry=False,
        source_arm_margin_rad=.005,production_raise_margin_rad=.08,
        production_raise_margin_not_yet_qualified=True)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(geometric_path_found=bool(paths),checked_states=[r['states'] for r in checks],
        failure=[r.get('failure') for r in checks])),flush=True)


if __name__=='__main__':main()
