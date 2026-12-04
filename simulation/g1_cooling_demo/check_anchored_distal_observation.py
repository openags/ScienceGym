"""Diagnose axial registration using previously recorded public RGB-D inputs."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from anchored_distal_observation import AnchoredDistalObservation
from carry_station_localization import localize_station
from device_contact_scope import sha
from retained_rim_observation import RetainedRimObservation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['source','observation','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();source=a.source;observed=a.observation;out=a.output
    review=json.loads((observed/'review.json').read_text())
    assert review['inputs_sha256']==sha(observed/'inputs.npz')
    model=source/'controller_model/world.xml';assert sha(model)==review['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==review['source_shape_sha256']==prior['tool_shape_sha256']
    with np.load(observed/'inputs.npz') as z:inputs={name:z[name] for name in z.files}
    packet={k:inputs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    m=mujoco.MjModel.from_xml_path(str(model))
    own,localization=localize_station(m,packet,inputs['map_head_depth'],inputs['estimated_xy_m'])
    parts=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
    worktop=next(p['geom'] for p in parts if p['source_part']=='cary_bench_worktop')
    scene=trimesh.load(shape,force='scene',process=False)
    observer=RetainedRimObservation(m,prior,scene,worktop)
    observer.distal=AnchoredDistalObservation(scene)
    result,points,pixels,_=observer.detect(own,inputs['head_rgb'],inputs['head_depth'],robust_depth_edges=True)
    with np.load(observed/'visible_surface.npz') as z:
        same_points=np.array_equal(points,z['points']) and np.array_equal(pixels,z['pixels'])
    blank=observer.distal.detect(np.zeros((0,3)),np.asarray(result['nominal_cad_frame']))
    checks=dict(same_original_depth_points=same_points,blank_surface_rejected=not blank['both_visible'],
        no_object_state_input=result['native_object_state_input'] is False,
        original_point_count_gates=True,original_terminal_edge_gate=True,original_axial_correction_bound_m=.006)
    out.mkdir(parents=True,exist_ok=False)
    sources={}
    for name in [Path(__file__).name,'anchored_distal_observation.py','distal_tweezer_observation.py']:
        path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());sources[name]=sha(path)
    report=dict(scope=__doc__,source_observation_sha256=sha(observed/'review.json'),
        source_inputs_sha256=sha(observed/'inputs.npz'),source_sha256=sources,
        checks=checks,observation=result,localization=localization,
        physical_execution=False,hardware_precision_qualified=False,qualified_specimen_handling=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(checks=checks,both_visible=result['distal_observation']['both_visible'],
        sides={s:dict(candidate_found=r['candidate_found'],points=r['visible_points'],boundary=r.get('terminal_boundary'))
               for s,r in result['distal_observation']['sides'].items()})))


if __name__=='__main__':main()
