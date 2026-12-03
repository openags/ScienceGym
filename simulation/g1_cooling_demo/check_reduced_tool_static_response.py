"""Compare nonlinear elastic interface response without asserting contact success.

Identical fixed-heel surface forces are applied mathematically to the source
and candidate components. The optimization minimizes passive spring energy
minus external work. These are elastic component load cases, not a robot
controller, actual sample grip, hardware calibration or a model adoption.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def interface(model,data,index):
    g=model.geom(f'negative_steel_arm_{index:02d}').id
    mid=int(model.geom_dataid[g]);start=int(model.mesh_vertadr[mid]);count=int(model.mesh_vertnum[mid])
    vertices=model.mesh_vert[start:start+count]@data.geom_xmat[g].reshape(3,3).T+data.geom_xpos[g]
    point=vertices.mean(0) if index!=22 else vertices[vertices[:,0]<=vertices[:,0].min()+1e-5].mean(0)
    b=int(model.geom_bodyid[g]);local=data.xmat[b].reshape(3,3).T@(point-data.xpos[b])
    return b,local


def response(path,loads):
    m=mujoco.MjModel.from_xml_path(str(path));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    points={i:interface(m,d,i) for i in [7,9,11,13,22]}
    root=np.sqrt(m.jnt_stiffness);jp=np.zeros((3,m.nv));jr=np.zeros((3,m.nv))
    def energy(x):
        d.qpos[:]=x/root;mujoco.mj_forward(m,d)
        value=.5*float(x@x);gradient=x.copy()
        for index,force in loads:
            b,local=points[index];world=d.xpos[b]+d.xmat[b].reshape(3,3)@local
            vector=np.array([0.,force,0.]);mujoco.mj_jac(m,d,jp,jr,world,b)
            value-=float(vector@world);gradient-=(jp.T@vector)/root
        return value,gradient
    fit=minimize(energy,np.zeros(m.nq),jac=True,method='BFGS',
        options=dict(gtol=1e-11,maxiter=2000))
    _,gradient=energy(fit.x);residual=float(np.max(abs(gradient*root)))
    if not np.isfinite(fit.x).all() or residual>1e-8:
        raise RuntimeError(f'Elastic equilibrium did not converge: {path.name}: {residual}: {fit.message}')
    positions=np.array([d.xpos[b]+d.xmat[b].reshape(3,3)@local for b,local in points.values()])
    rotation=d.body('negative_beam_22').xmat.reshape(3,3).copy()
    return dict(position=positions,rotation=rotation,qpos=d.qpos.copy(),
        maximum_residual_nm=residual,iterations=int(fit.nit))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('screen',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();source=a.screen/'source_component.xml';manifest=json.loads((a.screen/'review.json').read_text())
    assert manifest['source_component_sha256']==sha(source)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    cases=[]
    for finger in [7,9,11,13]:
        for force in [.3,.9,1.85,3.]:cases.append(dict(name=f'finger{finger}_{force}N',loads=[(finger,force)]))
    for finger in [7,9,11,13]:
        cases.append(dict(name=f'finger{finger}_3N_tip_opposing_0.25N',loads=[(finger,3.),(22,-.25)]))
    references=[response(source,c['loads']) for c in cases];rows=[];states={}
    for candidate in manifest['candidates']:
        count=candidate['requested_coordinates_per_arm'];path=a.screen/f'candidate_{count:02d}.xml'
        assert sha(path)==candidate['world_sha256']
        errors=[]
        for case,reference in zip(cases,references):
            result=response(path,case['loads']);difference=np.linalg.norm(result['position']-reference['position'],axis=1)
            angle=float(Rotation.from_matrix(result['rotation']@reference['rotation'].T).magnitude())
            errors.append(dict(name=case['name'],loads_n=case['loads'],maximum_position_difference_m=float(max(difference)),
                tip_position_difference_m=float(difference[-1]),tip_rotation_difference_rad=angle,
                equilibrium_residual_nm=result['maximum_residual_nm']))
            states[f'{count:02d}_{case["name"]}']=result['qpos']
        row=dict(coordinates_per_arm=count,cases=errors,
            maximum_interface_difference_m=max(e['maximum_position_difference_m'] for e in errors),
            maximum_tip_rotation_difference_rad=max(e['tip_rotation_difference_rad'] for e in errors),
            adopted=False,contact_response_tested=False)
        rows.append(row);print(json.dumps({k:v for k,v in row.items() if k!='cases'}),flush=True)
    np.savez_compressed(out/'static_states.npz',**states)
    report=dict(scope=__doc__,comparison_complete=True,source_screen_sha256=sha(a.screen/'review.json'),
        source_sha256=sha(__file__),cases=len(cases),rows=rows,states_sha256=sha(out/'static_states.npz'),
        contact_disabled_in_components=True,robot_execution=False,hardware_calibrated=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
