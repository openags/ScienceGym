"""Check geometry preservation and bounded native performance of box revision.

Recorded-state continuations diagnose speed and numerical behavior. They are
not a fresh sensor-controller execution or a complete contact qualification.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from static_box_collision import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('candidate',type=Path)
    p.add_argument('output',type=Path);p.add_argument('--steps',type=int,default=200)
    a=p.parse_args()
    if not 1<=a.steps<=2000:p.error('Use 1 to 2000 native steps per segment')
    run,candidate,out=[v.resolve() for v in [a.run,a.candidate,a.output]]
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'result.json').read_text())
    revision=json.loads((candidate/'revision.json').read_text())
    assert sha(run/'world.xml')==c['model_sha256']==revision['input_world_sha256']
    assert sha(candidate/'world.xml')==revision['world_sha256']
    assert sha(run/'trace.npz')==r['trace_sha256']
    models=[mujoco.MjModel.from_xml_path(str(folder/'world.xml')) for folder in [run,candidate]]
    original,changed=models
    conversions={row['geom']:row for row in revision['conversions']}
    datas=[]
    for m in models:
        d=mujoco.MjData(m);mujoco.mju_threadpool(d,4)
        d.qpos[:]=c['initial_qpos'];d.qvel[:]=c['initial_qvel']
        mujoco.mj_forward(m,d);datas.append(d)
    params=True;visuals=True
    for gid in range(original.ngeom):
        name=original.geom(gid).name;new=changed.geom(name).id
        for field in ['geom_contype','geom_conaffinity','geom_condim','geom_priority',
                      'geom_friction','geom_solref','geom_solimp','geom_margin','geom_gap']:
            params &= np.array_equal(getattr(original,field)[gid],getattr(changed,field)[new])
        vid=changed.geom(conversions[name]['visual_geom']).id if name in conversions else new
        for field in ['geom_type','geom_dataid','geom_matid','geom_rgba','geom_group']:
            visuals &= np.array_equal(getattr(original,field)[gid],getattr(changed,field)[vid])
        for field in ['geom_xpos','geom_xmat']:
            visuals &= np.array_equal(getattr(datas[0],field)[gid],getattr(datas[1],field)[vid])
    same_fields=['body_mass','body_inertia','body_ipos','body_iquat','jnt_range',
                 'actuator_gear','actuator_ctrlrange','mesh_vert','mesh_face','tex_data','mat_rgba']
    preserved={key:bool(np.array_equal(getattr(original,key),getattr(changed,key))) for key in same_fields}
    report=dict(scope=__doc__,source_contract_sha256=sha(run/'contract.json'),
        candidate_revision_sha256=sha(candidate/'revision.json'),source_trace_sha256=r['trace_sha256'],
        checks=dict(contact_parameters_preserved=bool(params),source_visuals_preserved=bool(visuals),**preserved),
        converted_geoms=len(conversions),rows=[],qualified_robot_handling=False)
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    def save():
        (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    save()
    if not all(report['checks'].values()):raise ValueError('Compiled correspondence failed')
    with np.load(run/'trace.npz') as trace:
        times=trace['time'].copy();q=trace['qpos'].copy();v=trace['qvel'].copy()
        ctrl=trace['ctrl'].copy();warm=trace['qacc_warmstart'].copy() if 'qacc_warmstart' in trace else None
    for start in [0.,55.,88.]:
        index=int(np.argmin(abs(times-start)));durations=[];states=[];warnings=[]
        for m in models:
            d=mujoco.MjData(m);mujoco.mju_threadpool(d,4)
            d.qpos[:]=q[index];d.qvel[:]=v[index];d.time=times[index]
            mujoco.mj_forward(m,d)
            if warm is not None:d.qacc_warmstart[:]=warm[index]
            started=time.perf_counter()
            for _ in range(a.steps):
                ci=min(len(ctrl)-1,int(np.searchsorted(times,d.time+1e-10,side='right')-1))
                d.ctrl[:]=ctrl[ci];mujoco.mj_step(m,d)
            durations.append(time.perf_counter()-started)
            states.append(np.r_[d.qpos,d.qvel]);warnings.append(d.warning.number.tolist())
        row=dict(start_time_s=float(times[index]),steps=a.steps,simulated_seconds=a.steps*original.opt.timestep,
            wall_seconds_original_candidate=durations,speedup=durations[0]/durations[1],
            maximum_state_difference=float(np.max(abs(states[0]-states[1]))),
            finite=bool(np.isfinite(states).all()),numerical_warning_counts=warnings)
        report['rows'].append(row);save();print(json.dumps(row),flush=True)
    report['status']='bounded_comparison_finished';save()


if __name__=='__main__':main()
