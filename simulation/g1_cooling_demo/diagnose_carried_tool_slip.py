"""Attribute recorded tool slip using private, restored native contact states.

This is offline diagnosis. Reconstructed forces are not exact native-history
replay and never become controller inputs or qualify a carrying episode.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np

from evaluate_tool_actuation_recording import rows, sha


def selected_rows(archive,name,indices):
    with archive.open(name+'.npy') as stream:
        version=np.lib.format.read_magic(stream)
        reader={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version]
        shape,fortran,dtype=reader(stream)
        assert len(shape)==2 and not fortran and not dtype.hasobject
        width=shape[1]*dtype.itemsize;cursor=0;values=[]
        for index in indices:
            stream.seek((index-cursor)*width,1)
            values.append(np.frombuffer(stream.read(width),dtype=dtype).copy());cursor=index+1
        return values


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--times',nargs='+',type=float,required=True);a=p.parse_args()
    run=a.run.resolve();out=a.output.resolve()
    contract=json.loads((run/'contract.json').read_text());result=json.loads((run/'result.json').read_text())
    assert sha(run/'contract.json')==result['contract_sha256']
    assert sha(run/'world.xml')==contract['model_sha256'] and sha(run/'trace.npz')==result['trace_sha256']
    with zipfile.ZipFile(run/'trace.npz') as z:
        times=rows(z,'time');indices=sorted(set(int(np.argmin(abs(times-t))) for t in a.times))
        trace={n:selected_rows(z,n,indices) for n in ['qpos','qvel','ctrl','qacc_warmstart']}
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    root=m.body('tweezer').id;tool={root}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    fingers={m.body(n).id for n in contract['allowed_tool_contact_bodies']}
    basis=None;samples=[];wrench=np.zeros(6)
    for k,index in enumerate(indices):
        d.time=float(times[index]);d.qpos[:]=trace['qpos'][k];d.qvel[:]=trace['qvel'][k]
        d.ctrl[:]=trace['ctrl'][k];d.qacc_warmstart[:]=trace['qacc_warmstart'][k];mujoco.mj_forward(m,d)
        wrist=d.site('right_wrist_reference');R=d.xmat[root].reshape(3,3)
        relative=wrist.xmat.reshape(3,3).T@(d.xpos[root]-wrist.xpos)
        if basis is None:basis=relative.copy()
        contacts=[];total=np.zeros(3)
        for ci,c in enumerate(d.contact):
            bs=list(map(int,m.geom_bodyid[c.geom]))
            if not (set(bs)&tool and set(bs)&fingers):continue
            mujoco.mj_contactForce(m,d,ci,wrench)
            tool_side=0 if bs[0] in tool else 1;finger_body=bs[1-tool_side]
            frame=c.frame.reshape(3,3);force=(1 if tool_side else -1)*frame.T@wrench[:3]
            total+=force
            velocity=[]
            for body in bs:
                jp=np.zeros((3,m.nv));jr=np.zeros_like(jp);mujoco.mj_jac(m,d,jp,jr,c.pos,body)
                velocity.append(jp@d.qvel)
            slip=frame@(velocity[1]-velocity[0]);mu=float(c.friction[0]);normal=float(wrench[0])
            contacts.append(dict(finger=m.body(finger_body).name,geoms=[m.geom(int(g)).name for g in c.geom],
                normal_force_n=normal,tangent_force_n=wrench[1:3].tolist(),friction=mu,
                sliding_friction_utilization=float(np.linalg.norm(wrench[1:3])/(mu*normal)) if normal>1e-8 else None,
                tangential_speed_m_s=float(np.linalg.norm(slip[1:])),
                source_tool_contact_m=(R.T@(c.pos-d.xpos[root])+contract['tool_physical_geometry']['root_in_asset_m']).tolist(),
                tool_local_force_n=(R.T@force).tolist()))
        samples.append(dict(time_s=float(d.time),wrist_relative_tool_root_m=relative.tolist(),
            wrist_relative_drift_m=(relative-basis).tolist(),drift_norm_m=float(np.linalg.norm(relative-basis)),
            tool_frame_gravity_m_s2=(R.T@m.opt.gravity).tolist(),total_finger_force_world_n=total.tolist(),contacts=contacts))
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,source_result_sha256=sha(run/'result.json'),source_trace_sha256=result['trace_sha256'],
        source_model_sha256=contract['model_sha256'],script_sha256=sha(out/Path(__file__).name),
        samples=samples,controller_receives_native_measurements=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    for row in samples:
        contacts=[c for c in row['contacts'] if c['normal_force_n']>.01]
        print(json.dumps(dict(time_s=row['time_s'],drift_m=row['drift_norm_m'],gravity=row['tool_frame_gravity_m_s2'],
            contacts=[{k:c[k] for k in ['finger','normal_force_n','sliding_friction_utilization','tangential_speed_m_s']} for c in contacts])),flush=True)


if __name__=='__main__':main()
