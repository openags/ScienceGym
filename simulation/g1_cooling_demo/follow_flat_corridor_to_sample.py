"""Observe the new carried tool and diagnose its actual sample approach.

The two observations come from one new corridor recording. Their map seeds
come from that controller's localization events, never from the physical root
pose. The following suffix explicitly starts from recorded state; it does not
receive continuity or success credit from the corridor.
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
    for name in ['source','upstream','request','output']:p.add_argument(name,type=Path)
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve();request=a.request.resolve()
    assert 'retained_cycle' not in json.loads(request.read_text())['sample_approach']
    names=['check_arrived_tool_observation.py','probe_fresh_sample_approach.py',
           'retained_rim_observation.py','held_tool_observation.py','distal_tweezer_observation.py',
           'optical_coupon_observation.py','observed_rim_planning.py','retained_sample_approach.py',
           'laboratory_actuation.py','tool_contact_guard.py','held_arm_planning.py','held_arm_approach.py']
    sources={n:sha(HERE/n) for n in names}
    out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'request.json').write_bytes(request.read_bytes());request=out/'request.json'
    record=dict(scope=__doc__,status='waiting_for_new_corridor_execution',source=str(source),
        upstream=str(a.upstream.resolve()),request_sha256=sha(request),source_sha256=sources,
        commands=[],qualified_complete_experiment=False,preceding_continuity_credited=False)
    def save():
        tmp=out/'pipeline.tmp';tmp.write_text(json.dumps(record,indent=2)+'\n');tmp.replace(out/'pipeline.json')
    def command(stage,script,*args):
        for name,digest in sources.items():
            if sha(HERE/name)!=digest:raise RuntimeError('Queued sample source changed: '+name)
        record['status']=stage
        item=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)],source_sha256=sha(HERE/script))
        record['commands'].append(item);save()
        with (out/(stage+'.log')).open('w') as log:
            child=subprocess.Popen(item['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            item['pid']=child.pid;save();item['exit_code']=child.wait();save()
        if item['exit_code']:raise RuntimeError(stage+' failed; evidence retained')
    save()
    try:
        while not (source/'result.json').exists():
            upstream=json.loads((a.upstream/'pipeline.json').read_text())
            if upstream['status']=='failed':raise RuntimeError('Corridor prerequisite failed: '+str(upstream.get('failure')))
            time.sleep(5.)
        result=json.loads((source/'result.json').read_text())
        if result['failure']:raise RuntimeError('New corridor execution failed: '+result['failure'])
        assert result['events_sha256']==sha(source/'events.json')
        assert result['contract_sha256']==sha(source/'contract.json')
        events=json.loads((source/'events.json').read_text())
        arm=next(e for e in reversed(events) if e.get('kind')=='sensor_based_station_arm_handoff')
        stand=next(e for e in reversed(events) if e.get('kind')=='sensor_based_station_stand_handoff')
        assert arm['time_s']<stand['time_s'] and not arm['object_pose_input'] and not stand['object_pose_input']
        robot=source/'controller_model/world.xml';memory=out/'rim_memory';current=out/'current_observation'
        record.update(source_result_sha256=sha(source/'result.json'),source_events_sha256=sha(source/'events.json'),
            map_seeds=dict(memory_event=arm['kind'],current_event=stand['kind'],
                memory_xy=arm['localization']['corrected_estimated_position_m'][:2],
                current_xy=stand['localization']['corrected_estimated_position_m'][:2]),
            memory_requested_time_s=stand['time_s']-.2)
        save()
        command('observe_retained_rim','check_arrived_tool_observation.py',source,robot,source,memory,
                '--estimated-xy',*record['map_seeds']['memory_xy'],'--time-s',record['memory_requested_time_s'],
                '--hd','--runtime-only','--robust-rim-depth')
        observation=json.loads((memory/'review.json').read_text())
        from observed_rim_planning import observed_memory
        observed_memory(observation)  # Requires both observed terminal edges and original sample.
        command('observe_arrived_stance','check_arrived_tool_observation.py',source,robot,source,current,
                '--estimated-xy',*record['map_seeds']['current_xy'],'--hd','--runtime-only','--robust-rim-depth')
        command('initialized_sample_approach','probe_fresh_sample_approach.py',source,current,memory,request,out/'approach')
        review=json.loads((out/'approach/review.json').read_text())
        if not review['passed_runtime_diagnostic']:raise RuntimeError('Initialized approach did not pass runtime checks')
        record.update(status='approach_diagnostic_finished_pending_independent_review',
            observation_review_sha256=sha(current/'review.json'),memory_review_sha256=sha(memory/'review.json'),
            approach_review_sha256=sha(out/'approach/review.json'),qualified_specimen_handling=False)
    except Exception as error:
        record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
