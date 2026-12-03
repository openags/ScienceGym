"""Privately score a recorded alignment hypothesis; never an actor input."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha


def angle(a,b):return float(np.rad2deg(np.arccos(np.clip(np.asarray(a)@b,-1.,1.))))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    c=json.loads((a.run/'contract.json').read_text());hypothesis=c['observed_plane_alignment']
    assert sha(a.run/'world.xml')==c['world_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=c['initial_qpos'];d.qvel[:]=c['initial_qvel'];mujoco.mj_forward(m,d)
    rows={};actual={}
    for side in ['positive','negative']:
        row=hypothesis['surfaces'][side]
        actual[side]=d.body(side+'_beam_22').xmat.reshape(3,3)@np.asarray(row['source_face_normal'])
        rows[side]=dict(observed_normal_error_degrees=angle(row['predicted_world_normal'],actual[side]),
            observed_surface_residual_m=row['surface_residual_m'])
    mid=actual['positive']-actual['negative'];mid/=np.linalg.norm(mid)
    target=np.asarray(hypothesis['target_sample_normal']);after=np.asarray(hypothesis['rotation_matrix'])@mid
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,surfaces=rows,
        native_midplane_before_degrees=angle(mid,target),native_midplane_after_command_degrees=angle(after,target),
        source_contract_sha256=sha(a.run/'contract.json'),source_world_sha256=sha(a.run/'world.xml'),
        source_sha256=sha(a.output/Path(__file__).name),uses_native_truth_for_offline_scoring=True,
        controller_feedback=False,physical_replay=False,qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)


if __name__=='__main__':main()
