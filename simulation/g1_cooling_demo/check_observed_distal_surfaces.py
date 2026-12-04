"""Evaluate experimental arm separation on frozen public RGB-D observations."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from observed_distal_surfaces import ObservedSurfaceDistalObservation, separate
from observed_rim_alignment import planar_flexure_prior
from retained_rim_observation import RetainedRimObservation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['source','observation','asset','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();source=a.source;observed=a.observation;out=a.output
    review=json.loads((observed/'review.json').read_text())
    assert review['inputs_sha256']==sha(observed/'inputs.npz')
    model=source/'controller_model/world.xml';assert sha(model)==review['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb'
    assert sha(shape)==review['source_shape_sha256']==prior['tool_shape_sha256']
    planar=planar_flexure_prior(a.asset,shape)
    with np.load(observed/'inputs.npz') as z:inputs={name:z[name] for name in z.files}
    packet={k:inputs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    m=mujoco.MjModel.from_xml_path(str(model))
    own,localization=localize_station(m,packet,inputs['map_head_depth'],inputs['estimated_xy_m'])
    parts=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
    worktop=next(p['geom'] for p in parts if p['source_part']=='cary_bench_worktop')
    scene=trimesh.load(shape,force='scene',process=False)
    observer=RetainedRimObservation(m,prior,scene,worktop)
    observer.distal=ObservedSurfaceDistalObservation(scene,planar)
    result,points,pixels,_=observer.detect(own,inputs['head_rgb'],inputs['head_depth'],robust_depth_edges=True)
    with np.load(observed/'visible_surface.npz') as z:
        same_points=np.array_equal(points,z['points']) and np.array_equal(pixels,z['pixels'])
    nominal=np.asarray(result['nominal_cad_frame'])
    blank=observer.distal.detect(np.zeros((0,3)),nominal)
    assigned,grouping=separate(points,nominal)
    single_rejected={side:not separate(points[item['indices']],nominal)[1]['two_surfaces_found']
        for side,item in assigned.items()}
    checks=dict(same_original_depth_points=same_points,blank_surface_rejected=not blank['both_visible'],
        single_observed_plane_rejected=all(single_rejected.values()) and len(single_rejected)==2,
        no_object_state_input=result['native_object_state_input'] is False,
        public_planar_asset_checked=planar['native_joint_state_read'] is False)
    out.mkdir(parents=True,exist_ok=False);sources={}
    for name in [Path(__file__).name,'observed_distal_surfaces.py','distal_tweezer_observation.py',
                 'observed_rim_alignment.py','retained_rim_observation.py']:
        path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());sources[name]=sha(path)
    report=dict(scope=__doc__,source_observation_sha256=sha(observed/'review.json'),
        source_inputs_sha256=sha(observed/'inputs.npz'),source_sha256=sources,
        checks=checks,passed_input_and_negative_checks=all(checks.values()),
        observation=result,localization=localization,single_plane_negative_cases=single_rejected,
        unchanged_detection_bounds=dict(minimum_points_per_arm=100,median_surface_residual_m=.0007,
            minimum_inlier_fraction=.9,maximum_terminal_axial_correction_m=.006),
        physical_execution=False,hardware_precision_qualified=False,qualified_specimen_handling=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(checks=checks,both_visible=result['distal_observation']['both_visible'],
        grouping=grouping,sides={s:dict(candidate_found=r['candidate_found'],points=r['visible_points'],
            fit=r.get('fit'),boundary=r.get('terminal_boundary'))
            for s,r in result['distal_observation']['sides'].items()})))
    if not all(checks.values()):raise SystemExit(1)


if __name__=='__main__':main()
