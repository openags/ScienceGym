"""Check the private mount classifier against fresh retained native seat traces.

Trace classification and explicit negative synthetic states are distinguished
from robot placement. These tests cannot qualify acquisition or manipulation.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_mount_audit import NativeMountAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','seats','output']:p.add_argument(n,type=Path)
    a=p.parse_args();scene,seats,out=[getattr(a,n).resolve() for n in ['scene','seats','output']]
    b=json.loads((scene/'binding.json').read_text());r=json.loads((seats/'review.json').read_text())
    assert sha(scene/'world.xml')==b['world_sha256']==r['source_world_sha256']
    assert sha(seats/'world.xml')==r['world_sha256']
    load(b['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    m=mujoco.MjModel.from_xml_path(str(seats/'world.xml'));rows=[];checks={}
    for label,expected in [('port_center',True),('cap_center',False)]:
        record=next(t for t in r['trials'] if t['case']==label)
        assert sha(seats/(label+'_trace.npz'))==record['trace_sha256']
        d=mujoco.MjData(m);audit=NativeMountAudit(m,port_body='source_panel')
        samples=np.load(seats/(label+'_trace.npz'))['samples']
        samples=samples[samples[:,0]>=2.5][::5];first_valid=None
        for row in samples:
            d.time=row[0];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
            mujoco.mj_forward(m,d);mount=audit.observe(d)
            if mount.valid and first_valid is None:first_valid=d.time
        checks[label+'_classified']=mount.valid is expected
        checks[label+'_dwell']=first_valid is None or first_valid-samples[0,0]>=.25-1e-9
        rows.append(dict(case=label,valid=mount.valid,expected=expected,first_valid_s=first_valid,diagnostics=audit.diagnostics))
        if label=='port_center':
            d.time+=.02;mujoco.mj_forward(m,d)
            checks['observation_gap_resets_mount']=not audit.observe(d).valid
            # Explicitly synthetic classifier inputs, not logged robot actions.
            d.joint('pike_reference_free').qpos[2]+=.001;d.time+=.005;mujoco.mj_forward(m,d)
            lifted=audit.observe(d)
            checks['unsupported_reference_rejected']=not lifted.valid and lifted.object_id is None
    out.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'ftir_mount_audit.py','ftir_process_adapter.py','ftir_process.py']:
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},cases=rows,
        native_seat_review_sha256=sha(seats/'review.json'),world_sha256=r['world_sha256'],
        sources_sha256={p.name:sha(p) for p in out.glob('*.py')},
        coupon_mounting_positive_case_tested=False,instrument_acquisition_qualified=False,robot_placement_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
