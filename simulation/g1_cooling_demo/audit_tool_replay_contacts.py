"""Compare cached contact bookkeeping to the frozen original verifier on real recorded states."""
import argparse
import json
from pathlib import Path
import time
import mujoco
import numpy as np
from device_contact_scope import sha
from tool_replay_contacts import ToolReplayContacts


def original(m,d,robot,tool,allowed,tray,floor,bench,limits,dex3):
    forces={'index':0.,'thumb':0.,**({'middle':0.} if dex3 else {})}
    support_force=unexpected_load=max_pen=support_pen=0.;unexpected=[]
    trace={'time':[0.]};i=0
    for ci, c in enumerate(d.contact):
        bs = [int(m.geom_bodyid[g]) for g in c.geom]; names = [m.geom(int(g)).name for g in c.geom]
        if not (set(bs)&(robot|tool|{tray})): continue
        is_tool = [b in tool for b in bs]; load = np.zeros(6); mujoco.mj_contactForce(m, d, ci, load)
        if sum(is_tool) == 1 and bool(set(bs)&robot) and not bool(set(bs)&allowed):
            unexpected_load = max(unexpected_load, max(0., float(load[0])))
        if sum(is_tool) == 1 and bool(set(bs)&allowed):
            body = next(m.body(b).name for b in bs if b in allowed)
            forces[next(f for f in forces if f in body)] += max(0., float(load[0]))
            max_pen = max(max_pen, -float(c.dist)); bound = limits['maximum_hand_tool_penetration_m']
        elif bool(set(bs)&tool) and (tray in bs or bool(set(names)&bench)):
            support_force += max(0., float(load[0])); support_pen = max(support_pen, -float(c.dist))
            bound = limits['maximum_passive_support_penetration_m']
        elif tray in bs and bool(set(names)&bench):
            bound = limits['maximum_passive_support_penetration_m']
        elif any('ankle_roll_link_collision' in n for n in names) and bool(set(names)&floor):
            bound = limits['maximum_sole_penetration_m']
        else: bound = limits['maximum_other_penetration_m']
        if c.dist < -bound and len(unexpected) < 30:
            unexpected.append(dict(time_s=float(trace['time'][i]), parts=names, penetration_m=-float(c.dist), bound_m=bound))
    return dict(forces=forces,support_force=support_force,unexpected_load=unexpected_load,
        hand_pen=max_pen,support_pen=support_pen,violations=[{k:v for k,v in x.items() if k!='time_s'} for x in unexpected])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','source','output']:p.add_argument(n,type=Path)
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text())
    frozen=(a.source/'verify_tool_grasp.py').read_text()
    start=frozen.index('        for ci, c in enumerate(d.contact):',frozen.index('def physics('));end=frozen.index('        loaded = ',start)
    expected='\n'.join(line[4:] for line in frozen[start:end].splitlines())
    assert expected in Path(__file__).read_text()
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    def descendants(name):
        ids={m.body(name).id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in ids:ids.add(b)
        return ids
    robot,tool=descendants('pelvis'),descendants('tweezer');allowed={m.body(n).id for n in c['allowed_tool_contact_bodies']};tray=m.body('carrier_tray').id
    parts=json.loads((a.run/'laboratory_import.json').read_text())['parts']
    floor={x['geom'] for x in parts if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    bench={x['geom'] for x in parts if x['source_part']=='ftir_bench_worktop'};limits=c['physical_acceptance'];dex3=True
    helper=ToolReplayContacts(m,robot,tool,allowed,tray,floor,bench,limits,dex3)
    with np.load(a.run/'trace.npz') as z:q=z['qpos'].copy();v=z['qvel'].copy();u=z['ctrl'].copy()
    indices=np.unique(np.linspace(0,len(q)-1,240).astype(int));times=[0.,0.];mismatches=[];observed=set();counts=[]
    for index in indices:
        d.qpos[:]=q[index];d.qvel[:]=v[index];d.ctrl[:]=u[index];mujoco.mj_forward(m,d)
        t=time.perf_counter();old=original(m,d,robot,tool,allowed,tray,floor,bench,limits,dex3);times[0]+=time.perf_counter()-t
        t=time.perf_counter();new=helper.measure(d);times[1]+=time.perf_counter()-t
        if old!=new:mismatches.append(dict(index=int(index),original=old,cached=new))
        observed.update(tuple(map(int,c.geom)) for c in d.contact);counts.append(d.ncon)
    a.output.mkdir(parents=True,exist_ok=False)
    for f in [Path(__file__),Path(__file__).with_name('tool_replay_contacts.py')]: (a.output/f.name).write_bytes(f.read_bytes())
    r=dict(scope=__doc__,passed=not mismatches,states_compared=len(indices),all_metrics_exactly_equal=not mismatches,
        distinct_contact_pairs=len(observed),maximum_contacts=max(counts),mismatches=mismatches,
        original_bookkeeping_seconds=times[0],cached_bookkeeping_seconds=times[1],bookkeeping_speedup=times[0]/times[1],
        speedup_is_end_to_end=False,original_verifier_sha256=sha(a.source/'verify_tool_grasp.py'),
        source_trace_sha256=sha(a.run/'trace.npz'),source_world_sha256=sha(a.run/'world.xml'),
        helper_sha256=sha(a.output/'tool_replay_contacts.py'),audit_sha256=sha(a.output/Path(__file__).name),
        physics_or_acceptance_changed=False,new_native_execution_credited=False)
    (a.output/'review.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r))
    raise SystemExit(0 if r['passed'] else 1)


if __name__=='__main__':main()
