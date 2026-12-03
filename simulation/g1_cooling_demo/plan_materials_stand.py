"""Screen a held-tool transition from walking crouch to a manipulation stance.

Uses retained native sensors and the public robot/map. The planning copy raises
the pelvis and changes waist posture while keeping both feet and the held-tool
wrist fixed. The empty arm retains its own joint posture and follows the torso.
It never initializes or changes a physical object. A screened path is not an
executed balance transition.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['observation','robot','grasp','output']:p.add_argument(name,type=Path)
    p.add_argument('--raise-m',type=float,default=.055)
    p.add_argument('--waist-pitch',type=float,default=-.3,help='Authored viewing/work posture, checked against source joint limits and contacts')
    p.add_argument('--base-shift-radius-m',type=float,default=0.,help='Permit a bounded pelvis translation with both feet and the held wrist fixed')
    p.add_argument('--source-assembly-review',type=Path,help='Bounded source ankle articulation mesh classification; native contacts remain checked')
    a=p.parse_args()
    if not 0.<=a.raise_m<=.065:p.error('Work stance rise must be 0 to 6.5 cm')
    if not -.4<=a.waist_pitch<=.4:p.error('Work/view posture pitch must be within 0.4 rad of neutral')
    if not 0.<=a.base_shift_radius_m<=.05:p.error('Bounded stance translation must be at most 5 cm')
    review=json.loads((a.observation/'review.json').read_text())
    assert review['inputs_sha256']==sha(a.observation/'inputs.npz')
    assert review['public_robot_sha256']==sha(a.robot)
    with np.load(a.observation/'inputs.npz') as z:raw={k:z[k] for k in z.files}
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    m=mujoco.MjModel.from_xml_path(str(a.robot))
    d,localization=localize_station(m,packet,raw.get('map_head_depth',raw['head_depth']),raw['estimated_xy_m'])
    initial=d.qpos.copy();initial_v=d.qvel.copy()
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    shape=a.grasp/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    classification=None
    if a.source_assembly_review:
        classification=json.loads(a.source_assembly_review.read_text())
        assert classification['public_model_sha256']==sha(a.robot)
    from held_stance_planning import screen_stance
    path,rows,failure=screen_stance(m,d,prior,tool,raise_m=a.raise_m,
        waist_pitch=a.waist_pitch,base_shift_radius_m=a.base_shift_radius_m,
        source_assembly=classification)
    a.output.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(a.output/'paths.npz',**({'stand':np.asarray(path)} if failure is None else {}))
    np.savez_compressed(a.output/'initial_estimate.npz',qpos=initial,qvel=initial_v)
    files=[Path(__file__).name,'held_stance_planning.py','source_proximity.py','robot_source_meshes.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passing_paths=int(failure is None),states=len(path),failure=failure,rows=rows,
        pelvis_rise_m=a.raise_m,waist_target_rad=[0.,0.,a.waist_pitch],base_shift_radius_m=a.base_shift_radius_m,whole_body_path=True,localization=localization,
        initial_estimate_sha256=sha(a.output/'initial_estimate.npz'),paths_sha256=sha(a.output/'paths.npz'),
        source_sensor_inputs_sha256=sha(a.observation/'inputs.npz'),public_robot_sha256=sha(a.robot),
        source_assembly_review_sha256=sha(a.source_assembly_review) if a.source_assembly_review else None,
        source_sha256={n:sha(a.output/n) for n in files},physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ['rows','localization']}))


if __name__=='__main__':main()
