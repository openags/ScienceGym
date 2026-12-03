"""Observe the actual new arrival before attempting its specimen continuation.

This extracts native sensor images at the original arm-to-stance boundary.
Runtime success allows diagnosis only; full native/controller qualification
remains a separate prerequisite for any claimed continuous route.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','observation','output']:p.add_argument(n,type=Path)
    p.add_argument('--runtime-pid',type=int,required=True)
    p.add_argument('--active-inspection',action='store_true');p.add_argument('--asset',type=Path);a=p.parse_args()
    if a.active_inspection and a.asset is None:p.error('Active inspection requires the declared source asset')
    run=a.run.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    names=['check_arrived_tool_observation.py','retained_rim_observation.py','held_tool_observation.py',
        'distal_tweezer_observation.py','optical_coupon_observation.py','tool_pose.py','robot_source_meshes.py',
        'carry_station_localization.py','tool_cameras.py','sensor_rendering.py','evaluate_tool_actuation_recording.py']
    if a.active_inspection:names+=['check_observed_distal_surfaces.py','observed_distal_surfaces.py','observed_rim_alignment.py']
    sources={n:sha(HERE/n) for n in names}
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_new_corridor_execution',run=str(run),runtime_pid=a.runtime_pid,
        source_sha256=sources,observation=str(a.observation.resolve()),qualified_complete_experiment=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    save()
    try:
        result_name='review.json' if a.active_inspection else 'result.json'
        while not (run/result_name).exists():
            try:os.kill(a.runtime_pid,0)
            except ProcessLookupError:raise RuntimeError('Corridor runtime ended without a result')
            time.sleep(5.)
        result=json.loads((run/result_name).read_text())
        if result['failure'] is not None:raise RuntimeError('Source runtime failed: '+str(result['failure']))
        if a.active_inspection:
            assert result['passed_runtime_diagnostic']
            contract=json.loads((run/'contract.json').read_text());grasp=Path(contract['source_run'])
            seed=result['final_controller_estimated_xy_m'];boundary=result['simulated_seconds']
        else:
            assert result['events_sha256']==sha(run/'events.json')
            events=json.loads((run/'events.json').read_text())
            marks=[e for e in events if e.get('kind')=='sensor_based_station_stand_handoff'];assert len(marks)==1
            mark=marks[0];seed=mark['localization']['initial_estimated_position_m'][:2]
            grasp=run;boundary=mark['time_s']
        for n,digest in sources.items():assert sha(HERE/n)==digest,n
        record.update(status='observe_arrived_stance',source_result_sha256=sha(run/result_name),
            selected_boundary_time_s=boundary,initial_own_map_xy_m=seed)
        argv=[sys.executable,str(HERE/'check_arrived_tool_observation.py'),str(run),str(grasp/'controller_model/world.xml'),
            str(grasp),str(a.observation.resolve()),'--estimated-xy',*map(str,seed),'--hd',
            '--robust-rim-depth']
        if not a.active_inspection:argv+=['--runtime-only','--time-s',str(boundary)]
        record['argv']=argv;save()
        with (out/'observation.log').open('w') as log:
            child=subprocess.Popen(argv,cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            record['observation_pid']=child.pid;save();record['exit_code']=child.wait()
        if record['exit_code']:raise RuntimeError('Observation extraction failed; evidence retained')
        observed=json.loads((a.observation/'review.json').read_text())
        record.update(status='observation_inputs_prepared',observation_review_sha256=sha(a.observation/'review.json'),
            original_view_both_tips_visible=observed['distal_observation']['both_visible'],
            original_view_specimen_found=observed['specimen_observation']['candidate_found'],
            active_inspection_and_sample_not_executed=True)
        if a.active_inspection:
            for n,digest in sources.items():assert sha(HERE/n)==digest,n
            split=a.observation.resolve().with_name(a.observation.name+'_surfaces')
            argv=[sys.executable,str(HERE/'check_observed_distal_surfaces.py'),str(grasp),str(a.observation.resolve()),str(a.asset.resolve()),str(split)]
            record.update(status='observe_active_surfaces',surface_output=str(split),surface_argv=argv,
                active_inspection_and_sample_not_executed=False,sample_not_executed=True);save()
            with (out/'surface_observation.log').open('w') as log:
                code=subprocess.call(argv,cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            if code:raise RuntimeError('Observed-surface input checks failed')
            fitted=json.loads((split/'review.json').read_text())
            visible=fitted['observation']['distal_observation']['both_visible']
            record.update(status='active_surfaces_observed' if visible else 'active_surfaces_insufficient',
                both_observed_tips_accepted=visible,surface_review_sha256=sha(split/'review.json'))
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
