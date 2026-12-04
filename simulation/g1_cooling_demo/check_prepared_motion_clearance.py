"""Screen recorded motion against added services, without transferring success.

Only kinematics are evaluated. Recorded source states are mapped by joint name
into a separate inspection model; this is not a new physical execution.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--runs',type=Path,nargs='+',required=True)
    p.add_argument('--interval',type=float,default=.01)
    a=p.parse_args();scene,out=a.scene.resolve(),a.output.resolve()
    if not 0.<a.interval<=.01:raise ValueError('Geometry sampling interval must be at most 10 ms')
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    prep=json.loads((scene/'prepared_station.json').read_text())
    assert prep['world_sha256']==sha(scene/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((scene/'initial_state.json').read_text())
    old_count=m.ngeom-prep['added_geoms']
    added=np.flatnonzero((m.geom_contype!=0)&(np.arange(m.ngeom)>=old_count))
    moving=np.flatnonzero(((m.geom_contype!=0)|(m.geom_conaffinity!=0))&
                         (m.body_weldid[m.geom_bodyid]>0)&(np.arange(m.ngeom)<old_count))
    results=[]
    for run in a.runs:
        run=run.resolve();contract=json.loads((run/'contract.json').read_text())
        result_path=run/('review.json' if (run/'review.json').exists() else 'result.json')
        result=json.loads(result_path.read_text())
        assert sha(run/'trace.npz')==result['trace_sha256']
        assert sha(run/'world.xml')==contract.get('world_sha256',contract.get('model_sha256',contract.get('plant_sha256')))
        load(contract.get('collision_plugins',[]),sha(Path(__file__).with_name('frozen_collision_plugins.py')))
        source=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
        trace=np.load(run/'trace.npz')
        if 'samples' in trace:
            times=trace['samples'][:,0];positions=trace['samples'][:,1:1+source.nq]
        else:times=trace['time'];positions=trace['qpos']
        mapping=[]
        for j in range(source.njnt):
            target=m.joint(source.joint(j).name);width=7 if source.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
            mapping.extend(zip(range(source.jnt_qposadr[j],source.jnt_qposadr[j]+width),range(target.qposadr[0],target.qposadr[0]+width)))
        source_qa,target_qa=np.array(mapping).T
        indices=np.unique(np.r_[np.searchsorted(times,np.arange(0.,times[-1],a.interval)).clip(max=len(times)-1),len(times)-1])
        near={};violations=[];queries=0
        for n,index in enumerate(indices):
            d.qpos[:]=initial['qpos'];d.qpos[target_qa]=positions[index,source_qa];mujoco.mj_kinematics(m,d)
            gaps=np.linalg.norm(d.geom_xpos[moving,None]-d.geom_xpos[added],axis=2)-m.geom_rbound[moving,None]-m.geom_rbound[added]
            for i,j in np.argwhere(gaps<.003):
                g,h=int(moving[i]),int(added[j]);distance=float(mujoco.mj_geomDistance(m,d,g,h,.003,None));queries+=1
                if distance>=.003:continue
                names=(m.geom(g).name,m.geom(h).name)
                row=near.setdefault(names,dict(distance_m=distance,time_s=float(times[index])))
                if distance<row['distance_m']:row.update(distance_m=distance,time_s=float(times[index]))
                if distance<-.00002 and len(violations)<20:violations.append(dict(parts=names,distance_m=distance,time_s=float(times[index])))
            if n%1000==0:print(json.dumps(dict(run=run.name,screened=n,total=len(indices),violations=len(violations))),flush=True)
        results.append(dict(run=str(run),source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
            source_review_sha256=sha(result_path),screened_states=len(indices),queries=queries,
            near_pairs=[dict(parts=k,**v) for k,v in near.items()],violations=violations,passed_geometry=not violations))
        (out/'progress.json').write_text(json.dumps(dict(completed_sources=results,all_sources_completed=False),indent=2)+'\n')
    report=dict(scope=__doc__,passed_motion_clearance=all(r['passed_geometry'] for r in results),
        world_sha256=sha(scene/'world.xml'),prepared_station_sha256=sha(scene/'prepared_station.json'),
        source_sha256=sha(out/Path(__file__).name),sampling_period_s=a.interval,
        added_external_geoms=len(added),moving_source_geoms=len(moving),runs=results,
        continuous_swept_volume_verified=False,source_physical_success_transferred=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_motion_clearance'],results=[dict(run=x['run'],violations=x['violations']) for x in results])),flush=True)
    raise SystemExit(0 if report['passed_motion_clearance'] else 1)


if __name__=='__main__':main()
