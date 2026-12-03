"""Exercise support-audit boundaries on the original coupon/support component.

The opening event is injected solely to test evaluator ordering. No robot or
tool is present, so this cannot qualify a manipulation or a release. Sleeping
is enabled in this private fixture to test read-only force reconstruction.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from support_placement_audit import SupportPlacementAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['fixture','recipe','output']:p.add_argument(name,type=Path)
    a=p.parse_args();fr=json.loads((a.fixture/'review.json').read_text());recipe=json.loads(a.recipe.read_text())
    assert fr['fixture_sha256']==sha(a.fixture/'fixture.xml') and fr['source_recipe_sha256']==sha(a.recipe)
    m=mujoco.MjModel.from_xml_path(str(a.fixture/'fixture.xml'))
    m.opt.enableflags |= int(mujoco.mjtEnableBit.mjENBL_SLEEP)
    d=mujoco.MjData(m);audit=SupportPlacementAudit(m,set(),recipe)
    d.joint('optical_witness_white_free').qpos[:]=np.r_[audit.center-audit.face,[1.,0.,0.,0.]]
    mujoco.mj_forward(m,d);checks={};read_only=True;failure=None;opened=False
    for step in range(round(.9/m.opt.timestep)):
        if not opened and d.time>=.3-1e-8:
            audit.set_events([dict(kind='oriented_tool_open_requested',time_s=float(d.time))]);opened=True
        mujoco.mj_step(m,d)
        before={key:getattr(d,key).copy() for key in ['qpos','qvel','ctrl','qfrc_applied','xfrc_applied','tree_asleep']}
        failure=audit.update(d,float(d.time-m.opt.timestep))
        read_only &= all(np.array_equal(value,getattr(d,key)) for key,value in before.items())
        if failure:break
    report=audit.report();checks.update(physical_support_measured=report['passed'],
        native_sleep_exercised=audit.sleep_recomputations>0,execution_state_unchanged=read_only,
        both_original_glass_supports_loaded=report['latest']['checks']['two_glass_supports_loaded'])
    early=SupportPlacementAudit(m,set(),recipe);early.set_events([dict(kind='oriented_tool_open_requested',time_s=float(d.time))])
    checks['opening_without_prior_support_dwell_rejected']=early.update(d,float(d.time)) is not None
    try:audit.set_events([])
    except ValueError:checks['deleted_open_event_rejected']=True
    else:checks['deleted_open_event_rejected']=False
    try:audit.set_events([dict(kind='oriented_tool_open_requested',time_s=.3),dict(kind='oriented_tool_open_requested',time_s=.4)])
    except ValueError:checks['duplicate_open_event_rejected']=True
    else:checks['duplicate_open_event_rejected']=False
    try:audit.update(d,audit.last_time+2*m.opt.timestep)
    except ValueError:checks['skipped_native_step_rejected']=True
    else:checks['skipped_native_step_rejected']=False
    checks={k:bool(v) for k,v in checks.items()};a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'support_placement_audit.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,support_report=report,
        source_fixture_review_sha256=sha(a.fixture/'review.json'),source_recipe_sha256=sha(a.recipe),
        source_sha256={name:sha(a.output/name) for name in files},tool_opening_event_is_evaluator_test_only=True,
        robot_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
