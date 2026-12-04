"""Compare interior-plane estimation on the original native planning images.

The detector receives recorded RGB-D/calibration only. Native geometry is
used afterwards for error scoring. These are planning images, not a new
robot run, calibrated hardware depth, or a placement qualification.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from copper_back_observation import detect as original_detect
from copper_back_precision import detect
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','geometry','frames','placement_screen','recipe','output']:p.add_argument(name,type=Path)
    a=p.parse_args();fr=json.loads((a.frames/'review.json').read_text());pr=json.loads((a.placement_screen/'review.json').read_text())
    assert fr['source_world_sha256']==sha(a.source/'world.xml') and fr['source_geometry_sha256']==sha(a.geometry/'review.json')
    assert fr['source_states_sha256']==sha(a.geometry/'reviewed_key_states.npz') and pr['source_recipe_sha256']==sha(a.recipe)
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    vertices=NativeMountAudit(m)._local_vertices(m.geom('optical_copper_witness').id)
    back=vertices.mean(0);back[2]=vertices[:,2].max()
    with np.load(a.geometry/'reviewed_key_states.npz') as z:states=z['qpos']
    recipe=json.loads(a.recipe.read_text());normal=np.asarray(recipe['support_normal_work'])
    placed_center=np.asarray(recipe['target_copper_paint_side_face_center_m'])+(.0005-recipe['preplacement_clearance_m'])*normal
    inputs=[];records=[]
    for row in fr['records']:
        path=a.frames/row['frame'];assert sha(path)==row['sha256']
        d.qpos[:]=states[row['index']];mujoco.mj_kinematics(m,d);body=d.body('optical_witness_white');R=body.xmat.reshape(3,3)
        inputs.append((path,body.xpos+R@back,R[:,2].copy(),True))
    for row in pr['records']:
        if 'frame' not in row:continue
        path=a.placement_screen/row['frame'];assert sha(path)==row['frame_sha256']
        inputs.append((path,placed_center,normal,False))
    for path,center,actual_normal,raised in inputs:
        with np.load(path) as z:args={k:z[k] for k in z.files}
        if raised:args['bounds']=args['bounds'].copy();args['bounds'][1,2]+=.07
        old=original_detect(**args);new=detect(**args)
        record=dict(frame=str(path),sha256=sha(path),previous_visible=old['candidate_found'],visible=new['candidate_found'],observation=new)
        for name,result in [('previous',old),('interior',new)]:
            if result['candidate_found']:
                candidate=result['candidate']
                record[name+'_center_error_m']=float(np.linalg.norm(np.asarray(candidate['center_m'])-center))
                record[name+'_normal_error_rad']=float(np.arccos(np.clip(np.asarray(candidate['normal_toward_camera'])@actual_normal,-1.,1.)))
        controls=dict(blank_rgb=not detect(**dict(args,rgb=np.zeros_like(args['rgb'])))['candidate_found'],
            missing_depth=not detect(**dict(args,depth=np.zeros_like(args['depth'])))['candidate_found'],
            wrong_radius=not detect(**args,radius_m=.006)['candidate_found'])
        if new['candidate_found']:
            C=args['world_from_rgb_camera'];point=np.asarray(new['candidate']['center_m']);local=(point-C[:3,3])@C[:3,:3]
            h,w=args['rgb'].shape[:2];f=h/(2*np.tan(np.deg2rad(float(args['rgb_fovy'])/2)))
            cut=int(np.rint(w/2-.5+f*local[0]/(-local[2])))
            occluded=args['rgb'].copy();occluded[:,max(0,min(w,cut)):]=0
            controls['occluded_half_disk']=not detect(**dict(args,rgb=occluded))['candidate_found']
        record['negative_controls']=controls;records.append(record)
        print(json.dumps({k:v for k,v in record.items() if k!='observation'}),flush=True)
    required={'planned_camera_044.npz','out_0.04_up_0.02_side_-0.06.npz'}
    checks=dict(required_turn_and_selected_placement_view_retained=all(
            any(Path(r['frame']).name==name and r['visible'] for r in records) for name in required),
        original_center_tolerance=all(r['interior_center_error_m']<.001 for r in records if r['visible']),
        precision_normal_target=all(r['interior_normal_error_rad']<.0003 for r in records if r['visible']),
        negative_controls=all(all(r['negative_controls'].values()) for r in records),
        some_visible_frames=any(r['visible'] for r in records))
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'copper_back_precision.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,records=records,
        source_frames_review_sha256=sha(a.frames/'review.json'),source_screen_review_sha256=sha(a.placement_screen/'review.json'),
        source_world_sha256=sha(a.source/'world.xml'),source_sha256={name:sha(a.output/name) for name in files},
        previously_visible_views_rejected=[r['frame'] for r in records if r['previous_visible'] and not r['visible']],
        only_selected_views_qualified=True,existing_turn_detector_replaced=False,
        native_pose_input_to_detector=False,live_observation_qualified=False,hardware_depth_calibrated=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
