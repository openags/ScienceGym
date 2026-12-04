"""Prepare an isolated continuous-turn runner with public visual refinement."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);a=p.parse_args()
    root=Path(__file__).resolve().parent;out=a.output.resolve()
    subprocess.run([sys.executable,str(root/'stage_continuous_flip_runner.py'),str(out)],check=True,cwd=root)
    stage=out/'simulation/g1_cooling_demo'
    file=stage/'observed_sample_flip_handoff.py';s=file.read_text()
    old='from observed_rim_flip_controller import ObservedRimFlipWithObservation'
    assert s.count(old)==1
    file.write_text(s.replace(old,'from visual_refined_rim_flip import VisualRefinedRimFlip as ObservedRimFlipWithObservation'))
    file=stage/'run_tool_grasp.py';s=file.read_text()
    anchor="'observed_pose_dwell.py','copper_back_observation.py'])"
    assert s.count(anchor)==1
    s=s.replace(anchor,"'observed_pose_dwell.py','copper_back_observation.py','visual_refined_rim_flip.py',\n            'copper_back_precision.py','public_placement_path.py','refinement_crouch_path.py'])")
    anchor="terminal_stage='retained_hover_above_prepared_glass_supports',minimum_final_hover_dwell_s=.5,"
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+"\n            visual_refinement=dict(maximum_corrections=1,maximum_wait_s=12.,additional_final_crouch_m=.005,\n                fresh_confirmation_required=True,original_observation_limits_retained=True),")
    file.write_text(s)
    file=stage/'observed_flip_sample_suffix.py';s=file.read_text()
    anchor="        self.finished=self.flip.finished"
    assert s.count(anchor)==1
    s=s.replace(anchor,"        self.events+= [dict(event,kind='sensor_based_visual_refinement',\n            refinement_kind=event['kind'],time_s=event['time_s']+self.flip_started) for event in self.flip.refinement_events]\n        self.events.sort(key=lambda event:event['time_s'])\n"+anchor)
    file.write_text(s)
    file=stage/'check_observed_flip_handoff.py';s=file.read_text()
    anchor="    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())"
    assert s.count(anchor)==1
    s=s.replace(anchor,"    files+=['visual_refined_rim_flip.py','refinement_crouch_path.py','public_placement_path.py','copper_back_precision.py']\n"+anchor)
    file.write_text(s)
    for name in ['observed_sample_flip_handoff.py','run_tool_grasp.py','observed_flip_sample_suffix.py']:
        compile((stage/name).read_bytes(),str(stage/name),'exec')
    manifest=json.loads((out/'source_manifest.json').read_text())
    manifest['selected_sha256']={file.name:sha(file) for file in stage.glob('*.py')}
    manifest['changed_modules']=[name for name,digest in manifest['source_sha256'].items()
        if digest!=manifest['selected_sha256'][name]]
    manifest.update(visual_refinement=True,refinement_stage_source_sha256=sha(__file__),
        initialized_state_splicing=False,continuous_execution_started=False)
    (out/'source_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(dict(stage=str(stage),changed=manifest['changed_modules'])),flush=True)


if __name__=='__main__':main()
