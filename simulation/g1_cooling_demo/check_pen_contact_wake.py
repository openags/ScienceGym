"""Check native pen/rest contact wake with a passive diagnostic impact.

Keep the original pen, parking rest and static laboratory support geometry.
A falling sphere is a test fixture, not a demo asset or robot operation.
Both cases use identical physics except the pen's native sleep eligibility.
"""
import argparse
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();run=a.run.resolve();out=a.output.resolve()
    contract=json.loads((run/'contract.json').read_text())
    assert sha(run/'world.xml')==contract['world_sha256']
    full=mujoco.MjModel.from_xml_path(str(run/'world.xml'));state=mujoco.MjData(full)
    state.qpos[:]=contract['initial_qpos'];state.qvel[:]=contract['initial_qvel'];mujoco.mj_forward(full,state)
    kept=['vacuum_pen','pen_parking_rest']
    initial={n:(state.joint(n+'_free').qpos.copy(),state.joint(n+'_free').qvel.copy()) for n in kept}
    barrel=state.geom('vacuum_pen_barrel');g=full.geom('vacuum_pen_barrel').id
    axis=barrel.xmat.reshape(3,3)[2]
    height=full.geom_size[g,1]*abs(axis[2])+full.geom_size[g,0]*np.linalg.norm(axis[:2])
    start=barrel.xpos.copy();start[2]+=height+.2
    root=ET.parse(run/'world.xml').getroot();world=root.find('worldbody')
    for child in list(world):
        if child.tag=='body' and child.get('name') not in kept+['laboratory_map']:world.remove(child)
    lab=world.find("body[@name='laboratory_map']")
    def remove_dynamic(parent):
        for child in list(parent):
            if child.tag=='body' and (child.find('joint') is not None or child.find('freejoint') is not None):
                parent.remove(child)
            else:remove_dynamic(child)
    remove_dynamic(lab)
    for tag in ['equality','actuator','sensor','contact']:
        element=root.find(tag)
        if element is not None:root.remove(element)
    fixture=ET.SubElement(world,'body',name='wake_probe',sleep='never',pos=' '.join(map(str,start)))
    ET.SubElement(fixture,'freejoint',name='wake_probe_free')
    ET.SubElement(fixture,'inertial',mass='.005',pos='0 0 0',diaginertia='3.2e-8 3.2e-8 3.2e-8')
    ET.SubElement(fixture,'geom',name='wake_probe_geom',type='sphere',size='.004',mass='.005')
    out.mkdir(parents=True,exist_ok=False);states={};contacts={};warnings={};forces={}
    for label,policy in [('baseline','never'),('sleeping','allowed')]:
        selected=copy.deepcopy(root);selected.find(".//body[@name='vacuum_pen']").set('sleep',policy)
        file=out/(label+'.xml');ET.ElementTree(selected).write(file,encoding='unicode')
        m=mujoco.MjModel.from_xml_path(str(file));d=mujoco.MjData(m)
        assert m.nu==m.nmocap==m.neq==0
        for name,(q,v) in initial.items():d.joint(name+'_free').qpos[:]=q;d.joint(name+'_free').qvel[:]=v
        mujoco.mj_forward(m,d)
        ids=[int(m.body_treeid[m.body(n).id]) for n in kept]
        pen=m.body('vacuum_pen').id;probe=m.body('wake_probe').id;record=[];loads=[];force=np.zeros(6)
        for _ in range(round(.8/m.opt.timestep)):
            mujoco.mj_step(m,d);normal=0.
            for ci in np.flatnonzero(np.any(m.geom_bodyid[d.contact.geom]==probe,axis=1)):
                contact=d.contact[int(ci)]
                if set(map(int,m.geom_bodyid[contact.geom]))=={pen,probe}:
                    mujoco.mj_contactForce(m,d,int(ci),force);normal+=max(0.,float(force[0]))
            record.append(np.r_[d.qpos,d.qvel]);loads.append(np.r_[d.time,d.tree_asleep[ids],normal])
        states[label]=np.asarray(record);contacts[label]=np.asarray(loads)
        warnings[label]=d.warning.number.tolist();forces[label]=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
    observed=contacts['sleeping'];loaded=np.flatnonzero(observed[:,-1]>1e-5)
    delta=abs(states['baseline']-states['sleeping'])
    checks=dict(positive_contact=bool(len(loaded)),
        pen_and_rest_asleep_before_contact=bool(len(loaded) and np.any(np.all(observed[:loaded[0],1:3]>=0,axis=1))),
        pen_and_rest_awake_during_contact=bool(len(loaded) and np.all(observed[loaded,1:3]<0)),
        position_difference=float(delta[:,:m.nq].max())<1e-5,
        velocity_difference=float(delta[:,m.nq:].max())<1e-3,
        no_warnings=not any(any(w) for w in warnings.values()),no_external_forces=not any(forces.values()))
    np.savez_compressed(out/'comparison.npz',**{k:v for label in states for k,v in
        [(label+'_states',states[label]),(label+'_contacts',contacts[label])]})
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        maximum_position_difference=float(delta[:,:m.nq].max()),maximum_velocity_difference=float(delta[:,m.nq:].max()),
        first_loaded_contact_s=None if not len(loaded) else float(observed[loaded[0],0]),
        source_world_sha256=sha(run/'world.xml'),source_contract_sha256=sha(run/'contract.json'),
        model_sha256={label:sha(out/(label+'.xml')) for label in states},source_sha256=sha(__file__),
        qualified_robot_operation=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
