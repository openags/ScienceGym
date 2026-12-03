"""Check that moving fixed geometry preserves robot/map/contact interfaces.

This checks the full named geometry inventory, declared public map, external
device channels and sensor definitions. It does not qualify a full trajectory
or authorize changing a currently running native model.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from laboratory_actuation import LaboratoryActuation
from probe_observed_rim_flip import original_guard_contract
from public_equipment_map_boundary import validate
from sample_contact_checks import CachedToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','candidate','public_map','output']:p.add_argument(key,type=Path)
    a=p.parse_args();r=json.loads((a.candidate/'review.json').read_text())
    assert r['passed_geometry_and_inertia'] and r['source_model_sha256']==sha(a.run/'world.xml')
    assert r['selected_model_sha256']==sha(a.candidate/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'))
    n=mujoco.MjModel.from_xml_path(str(a.candidate/'world.xml'))
    public=mujoco.MjModel.from_xml_path(str(a.public_map/'world.xml'))
    manifest=json.loads((a.public_map/'review.json').read_text())
    boundary=validate(public,a.public_map/'world.xml',a.public_map/'review.json')
    d=mujoco.MjData(n);pd=mujoco.MjData(public);mujoco.mj_forward(n,d);mujoco.mj_forward(public,pd)
    errors=[]
    for item in manifest['added_geometries']:
        actual=n.geom(item['geom']).id;known=public.geom(item['geom']).id
        errors.append(max(float(np.max(abs(d.geom_xpos[actual]-pd.geom_xpos[known]))),
                          float(np.max(abs(d.geom_xmat[actual]-pd.geom_xmat[known])))))
    laboratory=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    contract=dict(original_guard_contract(a.run),retained_specimen_contract={'guard_only':True})
    guards=[CachedToolContactGuard(model,contract,laboratory) for model in [m,n]]
    def signature(model,guard,i):
        body=int(model.geom_bodyid[i]);name=model.geom(i).name
        return [body in guard.robot,body in guard.tool,body in guard.allowed,
            body in guard.relevant,body==guard.tray,body==guard.coupon,
            name in guard.floor,name in guard.bench,name.startswith('optical_paint_coat')]
    changed=[m.geom(i).name for i in range(m.ngeom)
        if signature(m,guards[0],i)!=signature(n,guards[1],n.geom(m.geom(i).name).id)]
    old=LaboratoryActuation(m,public,vacuum_contact=True);new=LaboratoryActuation(n,public,vacuum_contact=True)
    checks=dict(public_map_manifest=boundary['passed'],
        public_fixed_geometry_frames=max(errors,default=0.)<=1e-10,
        all_geometry_guard_classes_preserved=not changed,
        external_device_interface=old.describe()==new.describe(),
        motor_channel_mapping=np.array_equal(old.motor_ids,new.motor_ids),
        device_channel_mapping=old.device_ids==new.device_ids)
    fields=['sensor_type','sensor_datatype','sensor_needstage','sensor_dim','sensor_adr',
            'sensor_objtype','sensor_objid','sensor_reftype','sensor_refid','sensor_cutoff','sensor_noise']
    checks.update({field:np.array_equal(getattr(m,field),getattr(n,field)) for field in fields})
    checks={key:bool(value) for key,value in checks.items()}
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,checked_named_geometries=m.ngeom,
        checked_public_geometries=len(errors),maximum_public_frame_difference=max(errors,default=0.),
        changed_contact_guard_classes=changed,source_model_sha256=sha(a.run/'world.xml'),
        candidate_model_sha256=sha(a.candidate/'world.xml'),candidate_geometry_review_sha256=sha(a.candidate/'review.json'),
        public_map_review_sha256=sha(a.public_map/'review.json'),source_sha256=sha(a.output/Path(__file__).name),
        native_execution_checked=False,production_model_changed=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
