"""Private geometric diagnosis of recorded sample contact; no controller input."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from tweezer_material_endpoints import endpoints


def vertices(model,data,geom):
    g=model.geom(geom).id;k=int(model.geom_dataid[g]);start=int(model.mesh_vertadr[k]);count=int(model.mesh_vertnum[k])
    return model.mesh_vert[start:start+count]@data.geom_xmat[g].reshape(3,3).T+data.geom_xpos[g]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run=a.run;out=a.output
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['trace_sha256']==sha(run/'trace.npz') and c['world_sha256']==sha(run/'world.xml')
    events=json.loads((run/'events.json').read_text())
    memory=next(e['memory'] for e in events if e.get('kind')=='sensor_based_active_rim_observation')
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    tips,source_points=endpoints(m,np.asarray(c['initial_qpos']))
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];finalq=z['final_qpos'];finalv=z['final_qvel']
    selected=[16.,56.,76.,81.,83.,84.,92.,94.859,95.,95.355]
    states=[]
    for time_s in selected:
        if time_s>r['simulated_seconds']:continue
        i=int(np.argmin(abs(samples[:,0]-time_s)));row=samples[i]
        states.append((float(row[0]),row[1:1+m.nq],row[1+m.nq:]))
    states.append((r['simulated_seconds'],finalq,finalv))
    records=[]
    for t,q,v in states:
        d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d)
        coupon=d.body('optical_witness_white');normal=coupon.xmat.reshape(3,3)[:,2]
        copper=vertices(m,d,'optical_copper_witness');center=copper.mean(0)
        h=(copper-center)@normal;radius=float(np.max(np.linalg.norm(copper-center-h[:,None]*normal,axis=1)))
        w=d.site('right_wrist_reference');predicted=np.asarray(memory['observed_tip_positions_in_wrist_m'])@w.xmat.reshape(3,3).T+w.xpos
        actual=[];side_rows={}
        for i,side in enumerate(['negative','positive']):
            b,point=tips[side];tip=d.xmat[b].reshape(3,3)@point+d.xpos[b];actual.append(tip)
            delta=tip-center;height=float(delta@normal);radial=float(np.linalg.norm(delta-normal*height))
            cloud=vertices(m,d,side+'_steel_arm_22');heights=(cloud-center)@normal
            side_rows[side]=dict(inner_tip_center_world_m=tip.tolist(),tip_height_above_copper_midplane_m=height,
                tip_radial_inset_m=radius-radial,terminal_mesh_height_bounds_m=[float(heights.min()),float(heights.max())],
                retained_memory_position_error_m=(predicted[i]-tip).tolist(),
                retained_memory_error_norm_m=float(np.linalg.norm(predicted[i]-tip)))
        contacts=[]
        for contact in d.contact:
            names=[m.geom(int(g)).name for g in contact.geom]
            if 'optical_copper_witness' in names and any('steel_arm_' in n for n in names):
                contacts.append(dict(parts=names,distance_m=float(contact.dist),position_m=contact.pos.tolist()))
        records.append(dict(time_s=t,copper_center_m=center.tolist(),copper_normal=normal.tolist(),
            copper_height_bounds_m=[float(h.min()),float(h.max())],copper_radius_m=radius,
            signed_inner_tip_gap_along_sample_normal_m=float((actual[0]-actual[1])@normal),
            sides=side_rows,poststate_contact_geometry=contacts))
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,source_trace_sha256=sha(run/'trace.npz'),source_runtime_review_sha256=sha(run/'review.json'),
        source_points=source_points,records=records,evaluation_only=True,controller_receives_result=False,
        exact_native_contact_history_replayed=False,qualified_sample_handling=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    for row in records:print(json.dumps(dict(time_s=row['time_s'],gap_m=row['signed_inner_tip_gap_along_sample_normal_m'],
        copper_height_bounds_m=row['copper_height_bounds_m'],sides=row['sides'],contacts=row['poststate_contact_geometry'])))


if __name__=='__main__':main()
