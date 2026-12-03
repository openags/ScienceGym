"""Continue the new tool from observed approach to an actual fresh sample chain.

An initialized work/hover/sample diagnostic and its independent native replay
must pass first. The fresh run then repeats pickup, corridor, observation and
sample handling in one plant. Every failed prerequisite remains visible.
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
    for name in ['source','approach_followup','cycle_request','corridor_delivery','tool','stroke','station',
                 'suffix','full_run','output']:p.add_argument(name,type=Path)
    a=p.parse_args();paths={n:getattr(a,n).resolve() for n in vars(a)};out=paths['output']
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    request=out/'request.json';request.write_bytes(paths['cycle_request'].read_bytes())
    names=['probe_fresh_sample_approach.py','verify_fresh_sample_suffix.py','run_flat_sample_chain.py',
        'run_tool_grasp.py','pickup_groot_actor.py','retained_grip_feedback.py','retained_rim_controller.py',
        'observed_rim_alignment.py','observed_rim_return.py','load_gated_rim_return.py','grasp_gated_rim_return.py',
        'retained_sample_approach.py','sample_cycle_monitor.py','laboratory_actuation.py',
        'postprocess_pickup_transport.py','verify_tool_grasp.py','verify_dex3_limits.py','render_tool_grasp.py']
    sources={n:sha(HERE/n) for n in names}
    record=dict(scope=__doc__,status='waiting_for_flat_sample_approach',paths={k:str(v) for k,v in paths.items()},
        request_sha256=sha(request),source_sha256=sources,commands=[],qualified_complete_experiment=False)
    def save():
        tmp=out/'pipeline.tmp';tmp.write_text(json.dumps(record,indent=2)+'\n');tmp.replace(out/'pipeline.json')
    def command(stage,script,*args):
        for n,digest in sources.items():
            if sha(HERE/n)!=digest:raise RuntimeError('Queued sample integration source changed: '+n)
        record['status']=stage
        entry=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)],source_sha256=sha(HERE/script))
        record['commands'].append(entry);save()
        with (out/(stage+'.log')).open('w') as log:
            proc=subprocess.Popen(entry['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            entry['pid']=proc.pid;save();entry['exit_code']=proc.wait();save()
        if entry['exit_code']:raise RuntimeError(stage+' failed; evidence retained')
    def pipeline_wait(path,wanted):
        while True:
            d=json.loads(path.read_text())
            if d['status']=='failed':raise RuntimeError('Prerequisite failed: '+str(path)+': '+str(d.get('failure')))
            if d['status']==wanted:return d
            time.sleep(5.)
    save()
    try:
        follow=paths['approach_followup']
        pipeline_wait(follow/'pipeline.json','approach_diagnostic_finished_pending_independent_review')
        previous=json.loads((follow/'approach/review.json').read_text());assert previous['passed_runtime_diagnostic']
        assert previous['contract_sha256']==sha(follow/'approach/contract.json')
        source=json.loads((follow/'approach/contract.json').read_text())
        assert Path(source['source_run']).resolve()==paths['source']
        suffix=paths['suffix'];native=suffix.with_name(suffix.name+'_replay')
        command('continuous_work_sample_suffix','probe_fresh_sample_approach.py',paths['source'],
                follow/'current_observation',follow/'rim_memory',request,suffix,'--retained-cycle')
        command('independent_suffix_replay','verify_fresh_sample_suffix.py',suffix,native)
        verified=json.loads((native/'review.json').read_text());assert verified['passed_independent_fresh_sample_suffix']
        record.update(status='waiting_for_new_corridor_independent_review',suffix_review_sha256=sha(native/'review.json'));save()
        pipeline_wait(paths['corridor_delivery']/'pipeline.json','verified_and_rendered')
        full=paths['full_run'];delivery=full.with_name(full.name+'_delivery')
        command('fresh_pickup_corridor_sample','run_flat_sample_chain.py',paths['station'],paths['source'],
                paths['tool'],paths['stroke'],request,full)
        command('full_run_checks_and_video','postprocess_pickup_transport.py',full,delivery)
        delivered=json.loads((delivery/'pipeline.json').read_text());assert delivered['status']=='verified_and_rendered'
        record.update(status='verified_sample_chain_rendered',delivery=str(delivery),delivery_sha256=sha(delivery/'pipeline.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
