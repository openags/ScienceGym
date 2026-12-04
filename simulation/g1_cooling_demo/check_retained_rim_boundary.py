"""Reproduce a retained observation through the runtime sensor-only boundary.

This checks the observation refactor and rejection of a plant model. It does
not qualify perception accuracy, manipulation, or continuity with a new run.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from retained_rim_observation import RetainedRimObservation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['observation','robot','grasp','plant','output']:
        parser.add_argument(name,type=Path)
    a=parser.parse_args()
    reference=json.loads((a.observation/'review.json').read_text())
    assert sha(a.observation/'inputs.npz')==reference['inputs_sha256']
    assert sha(a.robot)==reference['public_robot_sha256']
    shape=a.grasp/'object_shape_source/tool_shape.glb'
    assert sha(shape)==reference['source_shape_sha256']
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    assert sha(shape)==prior['tool_shape_sha256']
    with np.load(a.observation/'inputs.npz') as z:raw={k:z[k] for k in z.files}
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    model=mujoco.MjModel.from_xml_path(str(a.robot))
    own,_=localize_station(model,packet,raw.get('map_head_depth',raw['head_depth']),raw['estimated_xy_m'])
    parts=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
    worktop=next(p['geom'] for p in parts if p['source_part']=='cary_bench_worktop')
    scene=trimesh.load(shape,force='scene',process=False)
    observer=RetainedRimObservation(model,prior,scene,worktop)
    result,_,_,_=observer.detect(own,raw['head_rgb'],raw['head_depth'])
    checks={key:result[key]==reference[key] for key in ['observation','distal_observation',
        'specimen_observation','sensed_wrist_frame','nominal_cad_frame']}
    try:observer.detect(own,raw['head_rgb'][:100],raw['head_depth'])
    except ValueError:checks['mismatched_sensor_mode_rejected']=True
    else:checks['mismatched_sensor_mode_rejected']=False
    plant=mujoco.MjModel.from_xml_path(str(a.plant))
    try:RetainedRimObservation(plant,prior,scene,worktop)
    except ValueError:checks['plant_model_rejected']=True
    else:checks['plant_model_rejected']=False
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'retained_rim_observation.py','held_tool_observation.py',
        'distal_tweezer_observation.py','optical_coupon_observation.py','carry_station_localization.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        source_observation_sha256=sha(a.observation/'review.json'),source_inputs_sha256=sha(a.observation/'inputs.npz'),
        public_model_sha256=sha(a.robot),rejected_plant_sha256=sha(a.plant),
        source_sha256={n:sha(a.output/n) for n in files},native_object_state_input=False,
        physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=checks)),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
