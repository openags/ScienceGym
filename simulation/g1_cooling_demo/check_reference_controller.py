"""Compare reusable live control with a frozen, independently checked run.

Recorded motors replay the original native plant from its one initial state.
At each control tick the new module receives only that robot's own q/qvel;
its freshly computed commands are compared, never replaced by recorded poses.
This checks refactoring fidelity, not another successful physical episode.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load
from reference_controller import ReferenceController, make_recipe

SOURCE_BYTES={name:Path(__file__).with_name(name).read_bytes() for name in
    [Path(__file__).name,'reference_controller.py','balance.py','conic_balance.py']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','reach','robot_model','output']:parser.add_argument(n,type=Path)
    a=parser.parse_args();run,reach,robot,out=[getattr(a,n).resolve() for n in ['run','reach','robot_model','output']]
    contract=json.loads((run/'contract.json').read_text());result=json.loads((run/'review.json').read_text())
    assert result['contract_sha256']==sha(run/'contract.json') and result['trace_sha256']==sha(run/'trace.npz')
    assert contract['world_sha256']==sha(run/'world.xml') and contract['source_reach_sha256']==sha(reach/'review.json')
    assert contract['robot_model_sha256']==sha(robot)
    for name in ['balance.py','conic_balance.py']:
        assert contract['source_sha256'][name]==sha(Path(__file__).with_name(name))
    rr=json.loads((reach/'review.json').read_text());assert rr['paths_sha256']==sha(reach/'authored_paths.npz')
    load(contract['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));qmap=[];vmap=[]
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
        vmap.extend(range(source.dofadr[0],source.dofadr[0]+(6 if width==7 else 1)))
    with np.load(run/'trace.npz') as trace:
        controls=trace['motor_controls'].copy();d.qpos[:]=trace['initial_qpos'];d.qvel[:]=trace['initial_qvel']
    with np.load(reach/'authored_paths.npz') as paths:approach=paths[str(contract['candidate'])][:,qmap].copy()
    transfer=None
    if contract.get('motion') in {'cup_to_port','cup_port_cup'}:
        assert contract['transfer_paths_sha256']==sha(run/'transfer_paths.npz')
        with np.load(run/'transfer_paths.npz') as paths:transfer=paths[str(contract['candidate'])][:,qmap].copy()
    controller=ReferenceController(cm,d.qpos[qmap],approach,make_recipe(contract),transfer)
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    out.mkdir(parents=True,exist_ok=False)
    for name,contents in SOURCE_BYTES.items():(out/name).write_bytes(contents)
    stride=round(.001/m.opt.timestep);compared=0;maximum=0.;failure=None
    for step,expected in enumerate(controls):
        if step%stride==0:
            actual=controller.torque(d.qpos[qmap],d.qvel[vmap],float(d.time))
            error=float(np.max(abs(actual-expected)));maximum=max(maximum,error);compared+=1
            if error>1e-10:
                index=int(np.argmax(abs(actual-expected)))
                failure=dict(time_s=float(d.time),joint=cm.joint(int(cm.actuator_trnid[index,0])).name,
                    expected_nm=float(expected[index]),actual_nm=float(actual[index]),maximum_error_nm=error);break
        d.ctrl[:]=expected;mujoco.mj_step(m,d)
        if step%round(5./m.opt.timestep)==0:print(json.dumps(dict(replayed_seconds=float(d.time),maximum_command_error_nm=maximum)),flush=True)
    report=dict(scope=__doc__,passed=failure is None and compared==int(np.ceil(len(controls)/stride)),
        failure=failure,commands_compared=compared,maximum_command_error_nm=maximum,allowed_error_nm=1e-10,
        simulated_seconds=float(d.time),source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=sha(run/'trace.npz'),source_world_sha256=sha(run/'world.xml'),
        source_reach_sha256=sha(reach/'review.json'),source_robot_sha256=sha(robot),
        source_sha256={f.name:sha(f) for f in out.glob('*.py')},new_physical_success_count=0)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
