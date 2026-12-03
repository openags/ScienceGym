"""Replay recorded walking sensor packets through the station/key wrapper.

This checks policy integration against an already recorded walking run. It
does not execute new physics, replace independent native replay, or establish
that keys are visible or physically operable from the eventual terminal pose.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from station_key_controller import StationKeyController

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'station_key_controller.py','probe_station_step.py',
    'quasistatic_walking.py','quasistatic_station_route.py','quasistatic_turning.py',
    'balance.py','conic_balance.py','observations.py','dex3_ftir_actor.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','key_run','output']:p.add_argument(n,type=Path)
    a=p.parse_args();run,key_run,out=[getattr(a,n).resolve() for n in ['run','key_run','output']]
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['passed_development_diagnostic'] and r['contract_sha256']==sha(run/'contract.json')
    assert r['sensors_sha256']==sha(run/'sensors.npz') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and c['robot_model_sha256']==sha(key_run/'controller_model/world.xml')
    m=mujoco.MjModel.from_xml_path(str(key_run/'controller_model/world.xml'))
    full=mujoco.MjModel.from_xml_path(str(run/'world.xml'));q=[]
    for j in range(m.njnt):
        source=full.joint(m.joint(j).name);width=7 if m.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        q.extend(c['initial_qpos'][source.qposadr[0]:source.qposadr[0]+width])
    setup=json.loads((key_run/'policy_source/robot_setup.json').read_text())
    route=c.get('station_route') or [dict(kind='walk',goal_xy_m=c['goal_xy_m'])]
    controller=StationKeyController(m,np.array(q),route,setup)
    sensors=dict(np.load(run/'sensors.npz'));trace=dict(np.load(run/'trace.npz'))
    stride=round(c['controller_period_s']/c['physics_timestep_s'])
    out.mkdir(parents=True,exist_ok=False)
    for n,data in SOURCE_BYTES.items():(out/n).write_bytes(data)
    error=0.;compared=0;failure=None
    for i in range(len(sensors['time_s'])):
        packet={k:v[i] for k,v in sensors.items()};packet.update(depth=None,rgb=None)
        try:result=controller.update(packet)
        except (ValueError,RuntimeError) as exc:failure=str(exc);break
        error=max(error,float(np.max(abs(result['torque']-trace['motor_controls'][stride*i]))))
        compared+=1
        if i%10000==0:print(json.dumps(dict(sensor_packets_compared=compared,maximum_command_error=error)),flush=True)
    checks=dict(all_packets_compared=compared==len(sensors['time_s']),
        unchanged_walking_commands=error<1e-9,no_controller_failure=failure is None,
        same_completed_steps=controller.walk.walker.steps==r['completed_steps'],
        walking_finished=controller.walk.walker.finished)
    report=dict(scope=__doc__,passed_walking_policy_integration=bool(all(checks.values())),checks=checks,
        failure=failure,packets_compared=compared,maximum_torque_error_nm=error,
        handoff_exercised=bool(controller.events),controller_record=controller.record(),
        source_contract_sha256=sha(run/'contract.json'),source_sensors_sha256=sha(run/'sensors.npz'),
        source_trace_sha256=sha(run/'trace.npz'),source_sha256={n:sha(out/n) for n in MODULES},
        complete_station_key_sequence_qualified=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_walking_policy_integration'] else 1)


if __name__=='__main__':main()
