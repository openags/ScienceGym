"""Inspect recorded sample-window state without rerunning or altering a plant.

Partial journals support diagnosis only. A closed main cover does not establish
a closed sample compartment when its separate sliding window is still open.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from ftir_process_adapter import NativeInstrumentAdapter


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    p.add_argument('runs',type=Path,nargs='+')
    a=p.parse_args()
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    cases=[]
    for source in a.runs:
        run=source.resolve();contract=json.loads((run/'contract.json').read_text())
        assert contract['world_sha256']==sha(run/'world.xml')
        model=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
        data=mujoco.MjData(model)
        slider=int(model.joint('nicolet_door_slide').qposadr[0])
        cover=int(model.joint('nicolet_cover_hinge').qposadr[0])
        paths=[run/'trace.npz'];complete=paths[0].exists()
        if not complete:
            manifest=json.loads((run/'partial_trace/manifest.json').read_text())
            assert manifest['contract_sha256']==sha(run/'contract.json')
            paths=[]
            for chunk in manifest['chunks']:
                path=run/'partial_trace'/chunk['path']
                assert chunk['sha256']==sha(path)
                paths.append(path)
        states=[]
        for path in paths:
            with np.load(path) as trace:states.append(trace['samples'])
        states=np.concatenate(states)
        data.time=float(states[-1,0]);data.qpos[:]=states[-1,1:1+model.nq]
        data.qvel[:]=states[-1,1+model.nq:];mujoco.mj_forward(model,data)
        observed=NativeInstrumentAdapter(model).observe(data)
        first=np.flatnonzero(abs(states[:,1+slider])>=.001)
        cases.append(dict(run=str(run),contract_sha256=sha(run/'contract.json'),
            world_sha256=sha(run/'world.xml'),complete_trace=complete,
            trace_files=[dict(file=str(path),sha256=sha(path)) for path in paths],
            recorded_seconds=float(states[-1,0]),final_cover_angle_rad=float(data.qpos[cover]),
            final_window_travel_m=float(data.qpos[slider]),
            maximum_window_travel_m=float(np.max(abs(states[:,1+slider]))),
            first_window_open_s=float(states[first[0],0]) if len(first) else None,
            adapter_reports_compartment_closed=observed.cover_closed,
            full_experiment_qualified=False))
    result=dict(scope=__doc__,cases=cases,source_sha256=sha(out/Path(__file__).name),
        diagnosis='Existing dry-friction response permits passive slider creep during lid opening; a closed lid alone is insufficient.',
        required_action='Validate passive retention or physically close the slider, then run the continuous measurement again.',
        component_cover_motion_evidence_unchanged=True,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps([{k:v for k,v in c.items() if k!='trace_files'} for c in cases],indent=2))


if __name__=='__main__':main()
