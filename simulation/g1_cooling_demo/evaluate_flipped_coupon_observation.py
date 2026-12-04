"""Audit copper-back perception on declared offline native camera frames.

Detection receives RGB-D/calibration/worktop bounds only. Private geometry is
used afterwards to measure error. Planning images do not qualify live sensing.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from copper_back_observation import detect
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','geometry','frames','output']:p.add_argument(name,type=Path)
    a=p.parse_args();fr=json.loads((a.frames/'review.json').read_text())
    assert fr['source_world_sha256']==sha(a.source/'world.xml')
    assert fr['source_geometry_sha256']==sha(a.geometry/'review.json')
    assert fr['source_states_sha256']==sha(a.geometry/'reviewed_key_states.npz')
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    audit=NativeMountAudit(m);vertices=audit._local_vertices(m.geom('optical_copper_witness').id)
    point=vertices.mean(0);point[2]=vertices[:,2].max()
    with np.load(a.geometry/'reviewed_key_states.npz') as z:states=z['qpos']
    records=[]
    for frame in fr['records']:
        file=a.frames/frame['frame'];assert frame['sha256']==sha(file)
        with np.load(file) as z:args={k:z[k] for k in z.files}
        # The public turn recipe raises the sample 18 cm above its already
        # lifted position. Declare a 25 cm worktop volume, not a hidden pose.
        args['bounds']=args['bounds'].copy();args['bounds'][1,2]+=.07
        result=detect(**args);row=dict(index=frame['index'],frame_sha256=frame['sha256'],observation=result)
        controls=dict(blank_rgb=not detect(**dict(args,rgb=np.zeros_like(args['rgb'])))['candidate_found'],
            zero_depth=not detect(**dict(args,depth=np.zeros_like(args['depth'])))['candidate_found'],
            wrong_radius=not detect(**args,radius_m=.006)['candidate_found'])
        if result['candidate_found']:
            candidate=result['candidate'];center=np.asarray(candidate['center_m']);normal=np.asarray(candidate['normal_toward_camera'])
            C=args['world_from_rgb_camera'];local=(center-C[:3,3])@C[:3,:3];h,w=args['rgb'].shape[:2]
            f=h/(2*np.tan(np.deg2rad(float(args['rgb_fovy'])/2)))
            cut=int(np.rint(w/2-.5+f*local[0]/(-local[2])))
            hidden=args['rgb'].copy();hidden[:,max(0,min(w,cut)):]=0
            controls['occluded_half_disk']=not detect(**dict(args,rgb=hidden))['candidate_found']
            d.qpos[:]=states[frame['index']];mujoco.mj_kinematics(m,d)
            body=d.body('optical_witness_white');R=body.xmat.reshape(3,3);actual=body.xpos+R@point
            position_error=float(np.linalg.norm(center-actual));angle_error=float(np.arccos(np.clip(normal@R[:,2],-1.,1.)))
            row.update(private_evaluation_position_error_m=position_error,private_evaluation_normal_error_rad=angle_error,
                passed_pose_error=position_error<.001 and angle_error<.03)
        row['negative_controls']=controls;records.append(row)
    visible=[row for row in records if row['observation']['candidate_found']]
    passed=bool(visible) and all(row['passed_pose_error'] for row in visible) and all(all(row['negative_controls'].values()) for row in records)
    a.output.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'copper_back_observation.py']:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed_planning_camera_observation=passed,visible_pose_indices=[row['index'] for row in visible],
        frames=records,source_frame_review_sha256=sha(a.frames/'review.json'),source_geometry_sha256=sha(a.geometry/'review.json'),
        source_sha256={name:sha(a.output/name) for name in [Path(__file__).name,'copper_back_observation.py']},
        search_height_above_worktop_m=.25,private_object_pose_input_to_detector=False,
        live_camera_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=passed,visible=report['visible_pose_indices'],rows=[{k:v for k,v in row.items() if k!='observation'} for row in records])),flush=True)


if __name__=='__main__':main()
