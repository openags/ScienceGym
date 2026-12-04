"""Compare smaller native steps over a failed recorded control window.

Initialized open-loop numerical diagnostic only. Motor commands are held for
their original duration; geometry, material properties and contact parameters
are unchanged. This does not reproduce the controller or source sleep history.
"""
import argparse
import json
from pathlib import Path
import time
import tempfile
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','output']:p.add_argument(key,type=Path)
    p.add_argument('--start',type=float,default=19.)
    p.add_argument('--substeps',type=int,choices=[1,2,4],required=True)
    p.add_argument('--threads',type=int,choices=[0,4],default=4)
    p.add_argument('--sleep-idle-pen',action='store_true')
    p.add_argument('--duration',type=float)
    p.add_argument('--profile-timers',action='store_true')
    p.add_argument('--exclude-same-leaf',action='store_true')
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    if a.duration is not None and not 0.<a.duration<=1.:p.error('Profile window must be at most one second')
    if a.profile_timers and a.threads:p.error('Python timer callback profiling requires the serial native worker')
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert sha(run/'world.xml')==c['world_sha256'] and sha(run/'trace.npz')==r['trace_sha256']
    pen_revision=leaf_revision=None;world_bytes=(run/'world.xml').read_bytes()
    if a.sleep_idle_pen or a.exclude_same_leaf:
        with tempfile.TemporaryDirectory() as temporary:
            world=Path(temporary)/'world.xml';world.write_bytes(world_bytes)
            if a.sleep_idle_pen:
                from idle_pen_sleep import bind
                pen_revision=bind(world)
            if a.exclude_same_leaf:
                from tool_leaf_contact_scope import bind
                leaf_revision=bind(world)
            world_bytes=world.read_bytes();m=mujoco.MjModel.from_xml_path(str(world))
    else:m=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    m.opt.timestep=c['physics_timestep_s']/a.substeps
    with zipfile.ZipFile(run/'trace.npz') as z:
        row=rows(z,'samples',round(a.start/.001),round(a.start/.001)+1)[0]
        begin=round(row[0]/c['physics_timestep_s'])
        commands=rows(z,'motor_controls',begin,None if a.duration is None else begin+round(a.duration/c['physics_timestep_s']))
    d=mujoco.MjData(m);d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
    mujoco.mj_forward(m,d)
    if a.threads:mujoco.mju_threadpool(d,a.threads)
    copper=m.geom('optical_copper_witness').id;tips={m.geom(s+'_steel_arm_22').id for s in ['negative','positive']}
    first=None;peak=0.;records=[];started=time.monotonic();physics_seconds=0.
    if a.profile_timers:
        mujoco.set_mjcb_time(time.perf_counter);d.timer.duration[:]=0.;d.timer.number[:]=0
    for command in commands:
        d.ctrl[:]=command
        for _ in range(a.substeps):
            tick=time.perf_counter();mujoco.mj_step(m,d);physics_seconds+=time.perf_counter()-tick
            depth=0.
            for ci in np.flatnonzero(np.any(d.contact.geom==copper,axis=1)):
                contact=d.contact[int(ci)]
                if any(int(g) in tips for g in contact.geom):depth=max(depth,-float(contact.dist))
            peak=max(peak,depth)
            if depth>.00002 and first is None:first=dict(source_time_s=float(row[0]+d.time-m.opt.timestep),depth_m=depth)
            if np.any(d.warning.number) or not np.isfinite(d.qpos).all():raise RuntimeError('Numerical failure')
        records.append([row[0]+d.time,depth])
    timings=None
    if a.profile_timers:
        mujoco.set_mjcb_time(None)
        timings={name:dict(seconds=float(d.timer[int(value)].duration),calls=int(d.timer[int(value)].number))
            for name,value in mujoco.mjtTimer.__members__.items() if name!='mjNTIMER'}
    report=dict(scope=__doc__,substeps=a.substeps,native_timestep_s=m.opt.timestep,source_start_s=float(row[0]),
        maximum_terminal_contact_depth_m=peak,first_original_bound_violation=first,original_depth_bound_m=.00002,
        source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),source_sha256=sha(__file__),
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,warning_counts=d.warning.number.tolist(),
        threads=a.threads,idle_pen_sleep_revision=pen_revision,physics_wall_seconds=physics_seconds,terminal_constraints=int(d.nefc),
        native_timers=timings,python_timer_callback_enabled=a.profile_timers,
        leaf_contact_scope_revision=leaf_revision,
        terminal_tree_sleep_state={m.body(int(m.tree_bodyadr[t])).name:int(d.tree_asleep[t]) for t in range(m.ntree)},
        controller_reexecuted=False,source_qualification_transferred=False,complete_demo_qualified=False)
    out.mkdir(exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    if pen_revision is not None or leaf_revision is not None:(out/'world.xml').write_bytes(world_bytes)
    if pen_revision is not None:(out/'idle_pen_sleep.py').write_bytes(Path(__file__).with_name('idle_pen_sleep.py').read_bytes())
    if leaf_revision is not None:(out/'tool_leaf_contact_scope.py').write_bytes(Path(__file__).with_name('tool_leaf_contact_scope.py').read_bytes())
    np.savez_compressed(out/'contacts.npz',records=np.asarray(records),final_qpos=d.qpos,final_qvel=d.qvel)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
