"""Check native monitor boundaries using the actual recorded lifted-tool state.

This short component check exercises prefix equivalence and rejects missing
handoffs, skipped native steps and unsupported completion events. It does not
create a successful turn, edit an object pose during execution or credit a task.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from probe_observed_rim_flip import original_guard_contract
from retained_flip_outcome import RetainedFlipMonitor
from sample_contact_checks import CachedSampleCycleMonitor,CachedToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','recipe','output']:p.add_argument(name,type=Path)
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'review.json').read_text())
    assert sha(a.run/'contract.json')==r['contract_sha256'] and sha(a.run/'trace.npz')==r['trace_sha256']
    assert sha(a.run/'world.xml')==c['world_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));m.opt.timestep=c['physics_timestep_s'];d=mujoco.MjData(m)
    with np.load(a.run/'trace.npz') as z:d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    physical=original_guard_contract(a.run);guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    recipe=json.loads(a.recipe.read_text());contract=dict(final_support_window_start_s=1e6,observed_flip=recipe)
    args=(m,d,guard.tool,guard.allowed,contract)
    base=CachedSampleCycleMonitor(*args);candidate=RetainedFlipMonitor(*args)
    checks=dict(prefix_contact_outcomes_identical=True,prefix_lift_counters_identical=True,evaluator_does_not_edit_native_state=True)
    with zipfile.ZipFile(a.run/'trace.npz') as z:commands=rows(z,'motor_controls',0,80)
    for command in commands:
        d.ctrl[:]=command;mujoco.mj_step(m,d);q=d.qpos.copy();v=d.qvel.copy();ctrl=d.ctrl.copy()
        first=base.update(d,d.time-m.opt.timestep,0.);second=candidate.update(d,d.time-m.opt.timestep,0.)
        checks['prefix_contact_outcomes_identical'] &= first==second and base.loads==candidate.loads and base.jaw_loads==candidate.jaw_loads
        checks['prefix_lift_counters_identical'] &= base.peak_lift==candidate.peak_lift and base.held_s==candidate.held_s
        checks['evaluator_does_not_edit_native_state'] &= np.array_equal(q,d.qpos) and np.array_equal(v,d.qvel) and np.array_equal(ctrl,d.ctrl)
    review=candidate.report(d)
    checks['missing_handoff_rejected']=not review['passed'] and not review['checks']['one_live_turn_handoff']
    handoff=dict(kind='sensor_based_observed_flip_handoff',time_s=float(d.time),request=recipe,plant_reset=False,object_pose_input=False)
    duplicate=RetainedFlipMonitor(*args)
    try:duplicate.set_events([handoff,handoff])
    except ValueError:checks['duplicate_handoff_rejected']=True
    else:checks['duplicate_handoff_rejected']=False
    for field in ['plant_reset','object_pose_input']:
        wrong=dict(handoff);wrong[field]=True
        try:duplicate.set_events([wrong])
        except ValueError:checks[field+'_rejected']=True
        else:checks[field+'_rejected']=False
    gap=RetainedFlipMonitor(*args);gap.set_events([handoff]);gap.update(d,d.time,0.)
    try:gap.update(d,d.time+.002,0.)
    except ValueError:checks['skipped_native_steps_rejected']=True
    else:checks['skipped_native_steps_rejected']=False
    candidate.set_events([dict(kind='sensor_based_retained_hover',time_s=float(d.time),sample_released=False,placement_qualified=False)])
    review=candidate.report(d)
    checks['completion_event_without_actual_turn_rejected']=not review['passed'] and not review['checks']['ordered_observed_turn']
    checks['no_placement_or_demo_credit']=review['placement_qualified'] is False and review['complete_demo_qualified'] is False
    checks={k:bool(v) for k,v in checks.items()};a.output.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'retained_flip_outcome.py']:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_prefix_steps=len(commands),
        source_contract_sha256=sha(a.run/'contract.json'),source_trace_sha256=r['trace_sha256'],recipe_sha256=sha(a.recipe),
        source_sha256={name:sha(a.output/name) for name in [Path(__file__).name,'retained_flip_outcome.py']},
        initialized_component_only=True,whole_turn_tested=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
