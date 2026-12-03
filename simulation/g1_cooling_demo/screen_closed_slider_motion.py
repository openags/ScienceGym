"""Check known robot/reference motions against the retained closed slider.

This is a kinematic counterfactual, not execution or transferred qualification.
Only a private inspection state changes; the source recordings remain intact.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path);p.add_argument('runs',type=Path,nargs='+')
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    results=[]
    for source in a.runs:
        run=source.resolve();c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
        assert c['world_sha256']==sha(run/'world.xml') and r['trace_sha256']==sha(run/'trace.npz')
        model=mujoco.MjModel.from_xml_path(str(run/'world.xml'));data=mujoco.MjData(model)
        with np.load(run/'trace.npz') as z:samples=z['samples']
        bodies={model.body(n).id for n in ['pelvis','pike_reference','tweezer']}
        for b in range(model.nbody):
            if int(model.body_parentid[b]) in bodies:bodies.add(b)
        active=(model.geom_contype!=0)|(model.geom_conaffinity!=0)
        targets=np.flatnonzero(np.isin(model.geom_bodyid,list(bodies))&active)
        sliders=np.flatnonzero((model.geom_bodyid==model.body('nicolet_sliding_door').id)&active)
        qa=int(model.joint('nicolet_door_slide').qposadr[0]);violations=[];minimum=.003;queries=0
        indices=np.unique(np.r_[np.searchsorted(samples[:,0],np.arange(0.,samples[-1,0],.01)).clip(max=len(samples)-1),len(samples)-1])
        for index in indices:
            data.qpos[:]=samples[index,1:1+model.nq];data.qpos[qa]=0.
            mujoco.mj_kinematics(model,data)
            distances=np.linalg.norm(data.geom_xpos[sliders,None]-data.geom_xpos[targets],axis=2)-model.geom_rbound[sliders,None]-model.geom_rbound[targets]
            for i,j in np.argwhere(distances<.003):
                g,h=int(sliders[i]),int(targets[j]);gap=float(mujoco.mj_geomDistance(model,data,g,h,.003,None));queries+=1
                minimum=min(minimum,gap)
                if gap<-.00002 and len(violations)<20:
                    violations.append(dict(time_s=float(samples[index,0]),parts=[model.geom(g).name,model.geom(h).name],gap_m=gap))
        results.append(dict(run=str(run),trace_sha256=sha(run/'trace.npz'),world_sha256=sha(run/'world.xml'),
            screened_states=len(indices),queries=queries,minimum_gap_or_cutoff_m=minimum,
            violations=violations,passed_geometry=not violations))
        print(json.dumps(results[-1]),flush=True)
    passed=all(r['passed_geometry'] for r in results)
    (out/'review.json').write_text(json.dumps(dict(scope=__doc__,passed_geometry=passed,runs=results,
        source_sha256=sha(out/Path(__file__).name),sampling_period_s=.01,continuous_swept_volume_verified=False,
        actual_physical_execution=False,source_success_transferred=False),indent=2)+'\n')
    raise SystemExit(0 if passed else 1)


if __name__=='__main__':main()
