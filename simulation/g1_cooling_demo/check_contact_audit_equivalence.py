"""Compare vector bookkeeping with the original scalar contact predicates."""
import argparse
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from continuous_contact_audit import ContinuousContactAudit
from device_contact_scope import sha


def legacy(m,d,audit,phase,active):
    robot=audit.robot;ref=audit.reference;cup=audit.cup;fingers=set(audit.fingers)
    floors=set(np.flatnonzero(audit.floor));parts=set(np.flatnonzero(audit.opening_parts))
    closing=set(np.flatnonzero(audit.closing_parts));opening_fingers=set(audit.opening_fingers)
    closing_fingers=set(audit.closing_fingers);relevant=robot|(m.geom_bodyid==ref)
    peaks=dict(other=0.,intended=0.,sole=0.,reference_environment=0.)
    loads={b:0. for b in fingers};held=supported=optical=False;cover_load=0.;violations=[]
    for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
        ct=d.contact[int(ci)];g=list(map(int,ct.geom));bs=set(map(int,m.geom_bodyid[g]));names=[m.geom(x).name for x in g]
        force=np.zeros(6);mujoco.mj_contactForce(m,d,int(ci),force)
        if ref in bs and force[0]>.001:
            held|=bool(fingers.intersection(bs));supported|=cup in bs
            if 'pike_reference_optical_face' in names:optical=True
            for b in fingers.intersection(bs):loads[b]+=float(force[0])
        if not np.any(robot[g]):
            if ref in bs:
                peaks['reference_environment']=max(peaks['reference_environment'],-float(ct.dist))
                if ct.dist<-.00002:violations.append(dict(time_s=float(d.time),parts=names,depth_m=-float(ct.dist)))
            continue
        sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in names)
        reference=phase=='reference' and 'pike_reference_holder' in names and bool(fingers.intersection(bs))
        cover=phase=='open' and bool(parts.intersection(g)) and bool(opening_fingers.intersection(bs))
        cover|=phase=='close' and bool(closing.intersection(g)) and bool(closing_fingers.intersection(bs))
        key=active>=0 and bs=={audit.key_finger,audit.keys[active]}
        intended=reference or cover or key;kind='sole' if sole else 'intended' if intended else 'other'
        peaks[kind]=max(peaks[kind],-float(ct.dist));bound=.001 if sole else .00025 if intended else .00002
        if ct.dist<-bound:violations.append(dict(time_s=float(d.time),parts=names,depth_m=-float(ct.dist)))
        if cover:cover_load+=max(0.,float(force[0]))
    peaks.update(finger_force=max(loads.values()),cover_force=cover_load)
    return dict(peaks=peaks,violations=violations,held=held,supported=supported,optical_contact=optical)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    default=json.loads(Path('analysis/measurement_reference_close_sequence_01/contract.json').read_text())
    imported=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    source_names=['measurement_cover_reference_sequence_03','measurement_reference_close_sequence_01',
                  'measurement_station_enter_component_01','measurement_station_key_sequence_02']
    records=[];totals=[];detected=0
    for source_name in source_names:
        source=Path('analysis')/source_name;c=json.loads((source/'contract.json').read_text())
        m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
        robot={m.body('pelvis').id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in robot:robot.add(b)
        a=ContinuousContactAudit(m,np.isin(m.geom_bodyid,list(robot)),m.body('pike_reference').id,
            m.body('pike_reference_cap').id,[m.body(n).id for n in default['reference_finger_bodies']],
            [m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
             {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}],
            [m.geom(n).id for n in default['opening_intended_parts']],
            [m.body(n).id for n in default['opening_finger_bodies']],
            [m.geom(n).id for n in default['closing_intended_parts']],
            [m.body(n).id for n in default['closing_finger_bodies']])
        with np.load(source/'trace.npz') as z:
            samples=z['samples'];indices=np.unique(np.r_[np.linspace(0,len(samples)-1,65,dtype=int),len(samples)-1])
            for index in indices:
                row=samples[index];d.time=float(row[0]);d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
                mujoco.mj_forward(m,d)
                phase=next((s['name'] for s in reversed(c.get('phases',[])) if s['begin_s']<=d.time),'station_keys')
                active=2 if phase=='station_keys' else -1
                start=time.perf_counter();old=legacy(m,d,a,phase,active);t1=time.perf_counter()-start
                start=time.perf_counter();new=a.observe(d,phase,active);t2=time.perf_counter()-start
                assert old==new,(source_name,index,old,new)
                detected+=len(old['violations']);totals.append((t1,t2))
        records.append(dict(run=str(source),trace_sha256=sha(source/'trace.npz'),states=len(indices)))
    t=np.array(totals);result=dict(passed=True,scope=__doc__,native_states_compared=len(totals),
        violations_preserved=detected,sources=records,scalar_median_seconds=float(np.median(t[:,0])),
        vector_median_seconds=float(np.median(t[:,1])),bookkeeping_speedup=float(np.median(t[:,0])/np.median(t[:,1])),
        end_to_end_speedup_measured=False,physics_or_contact_mask_changed=False,qualification_transferred=False,
        source_sha256={n:sha(Path(n)) for n in ['continuous_contact_audit.py',Path(__file__).name]})
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
