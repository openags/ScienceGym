"""Exercise the real carrying-controller handoff with retained native sensors.

The preceding pickup is stubbed at its recorded handoff. This is a software
regression, not another pickup, navigation run or physical qualification.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mujoco
import numpy as np

from device_contact_scope import sha
from observations import robot_joints
import pickup_groot_actor as candidate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['source','prepared','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();source,prepared,out=a.source,a.prepared,a.output
    result=json.loads((source/'result.json').read_text())
    assert result['trace_sha256']==sha(source/'trace.npz')
    model=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
    plant=mujoco.MjModel.from_xml_path(str(source/'world.xml'));native=mujoco.MjData(plant)
    events=json.loads((source/'events.json').read_text())
    mark=next(e for e in events if e.get('kind')=='sensor_based_groot_loaded_handoff')
    with np.load(source/'trace.npz') as z:
        index=int(np.argmin(abs(z['time']-mark['time_s'])))
        native.qpos[:]=z['qpos'][index];native.qvel[:]=z['qvel'][index]
        preceding=z['ctrl'][index].copy()
    data=mujoco.MjData(model)
    for j in range(model.njnt):
        name=model.joint(j).name
        data.joint(j).qpos[:]=native.joint(name).qpos
        data.joint(j).qvel[:]=native.joint(name).qvel
    # Deliberately distinguish the preceding own-state estimate from truth.
    data.qpos[:2]+=[.012,-.008];mujoco.mj_forward(model,data)
    joints=robot_joints(model)
    packet=dict(time_s=mark['time_s'],joint_position=data.qpos[model.jnt_qposadr[joints]].copy(),
        joint_velocity=data.qvel[model.jnt_dofadr[joints]].copy(),imu_quaternion=data.qpos[3:7].copy(),
        imu_gyro=data.qvel[3:6].copy(),head_rgb=None,head_depth=None)
    prior=json.loads((prepared/'policy_source/tool_prior.json').read_text())
    prior['groot_policy_directory']=str(Path(__file__).parent/'locomotion_groot_policy')
    def preceding_init(self,m,public):
        self.m=m;self.fields=set(packet);self.loaded=SimpleNamespace(d=data)
        self.loaded_started=mark['time_s']-8.;self.poses=[]
    def preceding_update(self,obs):
        return dict(torque=preceding.copy(),error=None,failure=None,events=[])
    with patch.object(candidate.PickupTransport,'__init__',preceding_init),patch.object(candidate.PickupTransport,'update',preceding_update):
        actor=candidate.ToolActor(model,prior);response=actor.update(packet)
    nav=actor.groot.navigation
    checks=dict(real_controller_created=nav is not None,
        inherited_own_position=np.allclose(nav.odometry.d.qpos[:2],data.qpos[:2],atol=1e-8,rtol=0),
        holding_torque_continuity=actor.groot.handoff['maximum_initial_torque_error_nm']<1e-8,
        finite_first_command=np.isfinite(response['torque']).all(),
        first_packet_not_complete=not response['complete'],
        no_plant_reset=all(e.get('plant_reset') is False for e in response['events']))
    for i in range(1,251):
        observation=dict(packet,time_s=packet['time_s']+.001*i)
        response=actor.update(observation)
        if not np.isfinite(response['torque']).all():raise AssertionError('Nonfinite motor command')
    checks['consecutive_native_clock_packets']=actor.groot.last_time>.2499
    out.mkdir(parents=True,exist_ok=False)
    for file in [Path(__file__),Path(candidate.__file__)]: (out/file.name).write_bytes(file.read_bytes())
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        source_trace_sha256=sha(source/'trace.npz'),prepared_contract_sha256=sha(prepared/'contract.json'),
        check_sha256=sha(out/Path(__file__).name),actor_sha256=sha(out/Path(candidate.__file__).name),
        physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
