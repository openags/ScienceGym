"""Attribute a loaded-turn contact failure with a short recorded command window.

This initializes each diagnostic from a recorded position/velocity sample.
It does not restore solver/sleep history or reexecute the controller. Geometry,
mass, friction, commands and the original contact bounds are unchanged. Only
the explicitly reported integration/CCD settings vary. Baseline agreement is
required before attributing a difference to a numerical setting.
"""
import argparse
import json
from pathlib import Path
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from sample_contact_checks import CachedToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','output']:p.add_argument(name,type=Path)
    p.add_argument('--start',type=float,required=True)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert sha(run/'contract.json')==r['contract_sha256']
    assert sha(run/'trace.npz')==r['trace_sha256'] and sha(run/'world.xml')==c['world_sha256']
    laboratory_path=Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json'
    assert sha(laboratory_path)==c['original_guard_contract']['laboratory_import_sha256']
    laboratory=json.loads(laboratory_path.read_text())
    period=float(c['physics_timestep_s'])
    if period!=.0000125:raise ValueError('This comparison expects the declared 12.5 us source period')
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];qfinal=z['final_qpos'];vfinal=z['final_qvel']
    index=int(np.argmin(abs(samples[:,0]-a.start)));row=samples[index]
    if not 0.<r['simulated_seconds']-row[0]<=.2:raise ValueError('Use at most the final 200 ms')
    first=round(row[0]/period)
    with zipfile.ZipFile(run/'trace.npz') as z:commands=rows(z,'motor_controls',first)
    out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=[]
    for variant,substeps,tight in [('original',1,False),('half_step',2,False),('quarter_step',4,False),('tight_ccd',1,True)]:
        m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=period/substeps
        if tight:m.opt.ccd_tolerance=1e-12;m.opt.ccd_iterations=1000
        d=mujoco.MjData(m);d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];d.time=float(row[0])
        mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
        guard=CachedToolContactGuard(m,dict(c['original_guard_contract'],retained_specimen_contract={'guard_only':True}),laboratory)
        copper=m.geom('optical_copper_witness').id
        tips={m.geom(side+'_steel_arm_22').id for side in ['negative','positive']}
        peak=0.;violation=None;records=[];started=time.monotonic();warning=None
        qerror=verror=0.;comparison_count=0
        expected={round(s[0]/period):s for s in samples[index+1:]}
        expected[round(r['simulated_seconds']/period)]=np.r_[r['simulated_seconds'],qfinal,vfinal]
        for i,command in enumerate(commands):
            d.ctrl[:]=command
            for sub in range(substeps):
                mujoco.mj_step(m,d)
                current=guard.first_violation(d,d.time-m.opt.timestep)
                if current is not None and violation is None:violation=current
                depths=[-float(contact.dist) for contact in d.contact
                    if copper in contact.geom and any(int(g) in tips for g in contact.geom)]
                peak=max(peak,max(depths,default=0.))
                if i%8==0:records.append([d.time,max(depths,default=0.)])
                if np.any(d.warning.number) or not np.isfinite(d.qpos).all():
                    warning=d.warning.number.tolist();break
            if warning is not None:break
            step=first+i+1
            if step in expected:
                target=expected[step];comparison_count+=1
                qerror=max(qerror,float(np.max(abs(d.qpos-target[1:1+m.nq]))))
                verror=max(verror,float(np.max(abs(d.qvel-target[1+m.nq:]))))
        np.savez_compressed(out/(variant+'.npz'),contacts=np.asarray(records),final_qpos=d.qpos,final_qvel=d.qvel)
        item=dict(variant=variant,native_period_s=float(m.opt.timestep),ccd_tolerance_m=float(m.opt.ccd_tolerance),
            ccd_iterations=int(m.opt.ccd_iterations),source_start_s=float(row[0]),end_s=float(d.time),
            maximum_tip_penetration_m=peak,first_original_bound_violation=violation,
            compared_source_states=comparison_count,maximum_q_difference=qerror,maximum_v_difference=verror,
            numerical_warnings=warning,wall_seconds=time.monotonic()-started)
        result.append(item)
        baseline=result[0]
        report=dict(scope=__doc__,source_run=str(run),source_contract_sha256=sha(run/'contract.json'),
            source_trace_sha256=r['trace_sha256'],source_world_sha256=c['world_sha256'],source_sha256=sha(out/Path(__file__).name),
            baseline_reproduced=baseline['maximum_q_difference']<1e-10 and baseline['maximum_v_difference']<1e-7,
            cases=result,complete=len(result)==4,controller_reexecuted=False,plant_history_restored=False,
            physical_bounds_changed=False,selected_production_model_changed=False,complete_demo_qualified=False)
        (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(item),flush=True)


if __name__=='__main__':main()
