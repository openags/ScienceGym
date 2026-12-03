"""Measure specimen visibility in retained states using sensor-derived cameras.

Recorded physical states render pixels and supply a separate error evaluation.
The detector accepts only those pixels, proprioceptive camera poses and public
table bounds. No manipulation, navigation, or initialization is credited.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from frozen_collision_plugins import load
from optical_coupon_observation import detect
from quasistatic_walking import StanceEstimate
from tool_cameras import ToolCameras


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','robot','output']:p.add_argument(name,type=Path)
    p.add_argument('--hd',action='store_true',help='Evaluate an explicit native 1280 x 720 camera mode without modifying existing 640 x 480 recordings')
    a=p.parse_args();run,robot,out=a.run,a.robot,a.output
    contract=json.loads((run/'contract.json').read_text());review=json.loads((run/'review.json').read_text())
    assert review['trace_sha256']==sha(run/'trace.npz') and review['sensors_sha256']==sha(run/'sensors.npz')
    load(contract['collision_plugins'],sha(Path('frozen_collision_plugins.py')))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));own=mujoco.MjData(cm)
    estimator=StanceEstimate(cm,own,contract['runtime_robot_state']['initial_xy_prior'])
    with np.load(run/'trace.npz') as z:samples=z['samples']
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    times=[1.,5.,8.];selected={int(np.searchsorted(sensors['time_s'],t)) for t in times}
    out.mkdir(parents=True,exist_ok=False);camera=ToolCameras(m);rows=[]
    if a.hd:
        from sensor_rendering import depth_renderer
        camera.rgb.close();camera.depth.close()
        camera.rgb=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
        camera.depth=depth_renderer(m,720,1280)
    try:
        for i,t in enumerate(sensors['time_s']):
            if i>max(selected):break
            packet={k:v[i] for k,v in sensors.items()};packet['depth']=None;estimator.update(packet)
            if i not in selected:continue
            mujoco.mj_camlight(cm,own)
            native=samples[min(int(np.searchsorted(samples[:,0],t)),len(samples)-1)]
            d.qpos[:]=native[1:1+m.nq];d.qvel[:]=native[1+m.nq:];mujoco.mj_forward(m,d)
            frames=camera.read(d)
            def transform(name):
                c=cm.camera(name).id;T=np.eye(4);T[:3,:3]=own.cam_xmat[c].reshape(3,3);T[:3,3]=own.cam_xpos[c]
                return T,float(cm.cam_fovy[c])
            D,df=transform('head_depth');C,cf=transform('head_rgb')
            # Public material-table bounds, including the ordinary glass slide.
            parts=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
            worktop=next(part['geom'] for part in parts if part['source_part']=='cary_bench_worktop')
            g=cm.geom(worktop).id;mesh=int(cm.geom_dataid[g]);v=cm.mesh_vert[cm.mesh_vertadr[mesh]:cm.mesh_vertadr[mesh]+cm.mesh_vertnum[mesh]]
            v=v@own.geom_xmat[g].reshape(3,3).T+own.geom_xpos[g]
            lo,hi=v.min(0),v.max(0);lo[2]=hi[2]+.0005;hi[2]+=.18
            # The source glass slide can overhang the worktop. This is a
            # public work-surface search margin, not an object-pose input.
            lo[:2]-=.025;hi[:2]+=.025
            observed=detect(frames['head_rgb'],frames['head_depth'],D,C,df,cf,[lo,hi])
            blank=detect(np.zeros_like(frames['head_rgb']),frames['head_depth'],D,C,df,cf,[lo,hi])
            label=f'{float(t):.3f}';Image.fromarray(frames['head_rgb']).save(out/(label+'.png'))
            np.savez_compressed(out/(label+'.npz'),**frames,world_from_depth_camera=D,world_from_rgb_camera=C)
            row=dict(time_s=float(t),observation=observed,blank_rejected=not blank['candidate_found'],
                evaluator_root_error_m=(own.qpos[:3]-d.qpos[:3]).tolist())
            if observed['candidate_found']:
                # Error only: compare to the exposed source copper upper plane,
                # not its hidden mid-thickness origin or an assumed grasp pose.
                g=m.geom('optical_copper_witness').id;mesh=int(m.geom_dataid[g]);v=m.mesh_vert[m.mesh_vertadr[mesh]:m.mesh_vertadr[mesh]+m.mesh_vertnum[mesh]]
                vertices=v@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]
                body=d.body('optical_witness_white');rotation=body.xmat.reshape(3,3)
                # MuJoCo can recenter and rotate compiled mesh coordinates.
                # The source coupon's normal belongs to its body frame.
                local_vertices=(vertices-body.xpos)@rotation
                local=(local_vertices.min(0)+local_vertices.max(0))/2;local[2]=local_vertices[:,2].max()
                expected=body.xpos+rotation@local
                row.update(evaluator_upper_plane_center_m=expected.tolist(),
                    camera_estimate_bias_m=(np.asarray(observed['candidate']['center_m'])-expected).tolist())
            rows.append(row)
    finally:camera.close()
    for name in [Path(__file__).name,'optical_coupon_observation.py','quasistatic_walking.py']:
        (out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    record=dict(scope=__doc__,native_camera_mode=[1280,720] if a.hd else [640,480],frames=rows,source_trace_sha256=sha(run/'trace.npz'),source_sensors_sha256=sha(run/'sensors.npz'),
        code_sha256={p.name:sha(p) for p in out.glob('*.py')},physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps([dict(time_s=r['time_s'],found=r['observation']['candidate_found'],bias=r.get('camera_estimate_bias_m')) for r in rows]))


if __name__=='__main__':main()
