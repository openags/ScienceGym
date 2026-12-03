"""Compare cached and original checks on native steps and rejection fixtures."""
import argparse
import json
from pathlib import Path
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from sample_contact_checks import CachedToolContactGuard, CachedSampleCycleMonitor
from sample_cycle_monitor import SampleCycleMonitor
from tool_contact_guard import ToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','output']:p.add_argument(key,type=Path)
    a=p.parse_args();run=a.run;out=a.output
    c=json.loads((run/'contract.json').read_text());assert c['world_sha256']==sha(run/'world.xml')
    prior=json.loads((Path(c['source_run'])/'contract.json').read_text());prior['retained_specimen_contract']={'guard_only':True}
    transition=json.loads((run/'physics_period_transitions.json').read_text())[0]
    with zipfile.ZipFile(run/'trace.npz') as z:
        state=rows(z,'samples',round(transition['time_s']/.001),round(transition['time_s']/.001)+1)[0]
        commands=rows(z,'motor_controls',transition['native_step']+1,transition['native_step']+1001)
        finalq=rows(z,'final_qpos');finalv=rows(z,'final_qvel')
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=transition['selected_s'];d=mujoco.MjData(m)
    d.qpos[:]=state[1:1+m.nq];d.qvel[:]=state[1+m.nq:];mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    imported=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    old=ToolContactGuard(m,prior,imported);new=CachedToolContactGuard(m,prior,imported)
    old_monitor=SampleCycleMonitor(m,d,old.tool,old.allowed,{'final_support_window_start_s':81.})
    new_monitor=CachedSampleCycleMonitor(m,d,new.tool,new.allowed,{'final_support_window_start_s':81.})
    timings=[0.,0.];checks=dict(native_step_guards_identical=True,native_step_monitor_results_identical=True,
        native_step_outcome_reports_identical=True);force=np.zeros(6);force_error=0.
    relevant=np.isin(m.geom_bodyid,list(old.tool))
    for command in commands:
        d.ctrl[:]=command;mujoco.mj_step(m,d);now=float(d.time-m.opt.timestep)
        start=time.perf_counter();first=old.first_violation(d,now);result=old_monitor.update(d,now,0.);timings[0]+=time.perf_counter()-start
        start=time.perf_counter();second=new.first_violation(d,now);other=new_monitor.update(d,now,0.);timings[1]+=time.perf_counter()-start
        checks['native_step_guards_identical'] &= first==second
        checks['native_step_monitor_results_identical'] &= result==other
        checks['native_step_outcome_reports_identical'] &= old_monitor.report(d)==new_monitor.report(d)
        loads={b:0. for b in old.allowed}
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];bs=set(map(int,m.geom_bodyid[contact.geom]))
            if len(bs&old.tool)!=1:continue
            mujoco.mj_contactForce(m,d,int(ci),force)
            for b in bs&old.allowed:loads[b]+=max(0.,float(force[0]))
        force_error=max(force_error,max(abs(loads[b]-new_monitor.loads[b]) for b in loads))
    checks['finger_loads_match_original_reader']=force_error<1e-12
    d.qpos[:]=finalq;d.qvel[:]=finalv;mujoco.mj_forward(m,d)
    previous=old.first_violation(d,float(d.time));current=new.first_violation(d,float(d.time))
    checks['recorded_penetration_failure_preserved']=previous is not None and previous==current
    # These alter only a copied contact label/distance for rejection tests.
    # They are not claimed to be native physical contacts and are never stepped.
    geoms=d.contact.geom.copy();distances=d.contact.dist.copy()
    d.contact.dist[:]=0.
    paint=int(np.flatnonzero(new.paint_geoms)[0]);tool=m.geom('negative_steel_arm_22').id
    d.contact[0].geom[:]=[paint,tool]
    one=old.first_violation(d,0.);two=new.first_violation(d,0.)
    checks['protected_coating_fixture_rejected']=one==two and one is not None and one.get('reason')=='Protected sample coating contact'
    monitor_args=(m,d,old.tool,old.allowed,{'final_support_window_start_s':81.})
    one=SampleCycleMonitor(*monitor_args);two=CachedSampleCycleMonitor(*monitor_args)
    checks['protected_coating_monitor_fixture_rejected']=one.update(d,0.,0.)==two.update(d,0.,0.)=='Tool touched the sample coating'
    d.contact.geom[:]=geoms;d.contact.dist[:]=distances
    for ci in range(d.ncon):
        mujoco.mj_contactForce(m,d,ci,force);bs=set(map(int,m.geom_bodyid[d.contact[ci].geom]))
        if force[0]>.05 and len(bs&old.tool)==1 and bs&old.allowed:break
    else:raise RuntimeError('Missing loaded contact for foreign-support rejection fixture')
    for side in range(2):
        if int(m.geom_bodyid[d.contact[ci].geom[side]]) in old.allowed:d.contact[ci].geom[side]=m.geom('lab_part_429').id
    one=SampleCycleMonitor(*monitor_args);two=CachedSampleCycleMonitor(*monitor_args)
    checks['foreign_support_fixture_rejected']=one.update(d,0.,0.)==two.update(d,0.,0.)=='Unintended tool support during sample manipulation'
    checks['foreign_support_evidence_identical']=one.report(d)==two.report(d)
    d.contact.geom[:]=geoms;d.contact.dist[:]=distances
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_steps_compared=len(commands),
        maximum_finger_load_reader_error_n=force_error,original_check_wall_s=timings[0],cached_check_wall_s=timings[1],
        check_only_speedup=timings[0]/timings[1],source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=sha(run/'trace.npz'),source_sha256=sha(Path(__file__)),
        helper_sha256=sha(Path(__file__).with_name('sample_contact_checks.py')),
        collision_pairs_disabled=False,acceptance_limits_changed=False,live_run_modified=False,
        fixture_contacts_are_physical_evidence=False,physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
