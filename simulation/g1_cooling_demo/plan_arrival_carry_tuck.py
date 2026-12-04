"""Plan a station-entry tuck from the failed episode's recorded public inputs."""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
import trimesh

from arrival_carry_clearance import plan
from carry_station_localization import localize_station
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--public-equipment-map',type=Path);a=p.parse_args()
    source=a.source;out=a.output
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'result.json').read_text())
    assert r['sensors_sha256']==sha(source/'sensors.npz') and r['events_sha256']==sha(source/'events.json')
    event=next(e for e in json.loads((source/'events.json').read_text()) if e.get('kind')=='sensor_based_station_arrival_handoff')
    frames=json.loads((source/'camera_index.json').read_text())
    frame=next(f for f in frames if abs(f['time_s']-event['time_s'])<1e-8)
    assert sha(source/frame['file'])==frame['sha256']
    with np.load(source/frame['file']) as z:depth=z['head_depth'].copy()
    with zipfile.ZipFile(source/'sensors.npz') as z:
        times=rows(z,'time_s');i=int(np.argmin(abs(times-event['time_s'])));assert abs(times[i]-event['time_s'])<1e-8
        packet={k:rows(z,k,i,i+1)[0] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    robot=source/'controller_model/world.xml'
    map_review=None
    if a.public_equipment_map:
        map_review=json.loads((a.public_equipment_map/'review.json').read_text())
        assert map_review['passed'] and map_review['public_input_sha256']==sha(robot)
        assert map_review['declared_scene_xml_sha256']==sha(source/'world.xml')
        robot=a.public_equipment_map/'world.xml';assert map_review['world_sha256']==sha(robot)
    model=mujoco.MjModel.from_xml_path(str(robot))
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    own,localization=localize_station(model,packet,depth,event['localization']['initial_estimated_position_m'][:2])
    before=own.qpos.copy();velocity=own.qvel.copy()
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    path,report=plan(model,own,prior,tool,prior['carrying_station_arrival'])
    out.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(out/'inputs.npz',**{k:v for k,v in packet.items() if k!='depth'},head_depth=depth,
        initial_controller_qpos=before,initial_controller_qvel=velocity)
    if path is not None:np.savez_compressed(out/'paths.npz',path=path)
    files=[Path(__file__),Path('arrival_carry_clearance.py')]
    for f in files:(out/f.name).write_bytes(f.read_bytes())
    report.update(scope=__doc__,source_run=str(source.resolve()),source_time_s=event['time_s'],
        public_robot_sha256=sha(robot),source_contract_sha256=sha(source/'contract.json'),
        source_trace_sha256=r['trace_sha256'],source_sensors_sha256=r['sensors_sha256'],
        source_camera_frame_sha256=frame['sha256'],localization=localization,
        path_available=path is not None,source_sha256={f.name:sha(out/f.name) for f in files},
        public_model=str(robot.resolve()),public_static_map_review=map_review,
        physical_acceptance=c['physical_acceptance'],physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(path_available=path is not None,baseline=report['baseline'],
        selected_shift=None if report.get('selected') is None else report['selected']['shift_in_pelvis_m'])),flush=True)


if __name__=='__main__':main()
