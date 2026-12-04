"""Continue a successful retained-grasp correction into actual continuous runs.

First execute and independently replay the production work/hover/sample handoff
as an initialized diagnostic. Only then start a fresh pickup/corridor/sample
attempt. No result from an earlier initialization is credited to the new run.
This pipeline stops on a failed prerequisite and preserves every output.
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
    for name in ['prerequisite','controller_review','native_review','request','suffix','full_run','output']:
        p.add_argument(name,type=Path)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    request=a.request.resolve();planned=json.loads(request.read_text())
    contract=planned['sample_approach']['retained_cycle']
    assert contract['load_gated_release'] and contract.get('closure_wrist_advance_m',0.)==0.
    record=dict(scope=__doc__,status='waiting_for_grasp_correction',request_sha256=sha(request),
        prerequisite=str(a.prerequisite.resolve()),suffix=str(a.suffix.resolve()),full_run=str(a.full_run.resolve()),
        commands=[],integration_source_sha256={n:sha(HERE/n) for n in [
            'pickup_groot_actor.py','probe_fresh_sample_approach.py','retained_sample_approach.py',
            'retained_rim_controller.py','retained_grip_feedback.py','observed_rim_return.py','load_gated_rim_return.py',
            'grasp_gated_rim_return.py','run_tool_grasp.py','run_pickup_work_stance.py','verify_fresh_sample_suffix.py']},
        complete_demo_qualified=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    def wait(path):
        while not path.exists():time.sleep(5.)
        return json.loads(path.read_text())
    def command(stage,script,*args):
        for name,digest in record['integration_source_sha256'].items():
            if sha(HERE/name)!=digest:raise RuntimeError('Queued integration source changed; review and resubmit: '+name)
        record['status']=stage
        entry=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)],source_sha256=sha(HERE/script))
        record['commands'].append(entry);save()
        with (out/(stage+'.log')).open('w') as log:
            process=subprocess.Popen(entry['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            entry['pid']=process.pid;save();entry['exit_code']=process.wait();save()
        if entry['exit_code']:raise RuntimeError(stage+' failed; its result and log are preserved')
    save()
    try:
        run=a.prerequisite.resolve();result=wait(run/'review.json')
        if not result['passed_development_diagnostic']:raise RuntimeError('Prerequisite grasp correction failed')
        original=json.loads((run/'contract.json').read_text())
        assert sha(run/'contract.json')==result['contract_sha256']
        assert bool(original['observed_return'].get('grasp_load_gate'))==bool(contract.get('load_gated_lift'))
        assert original['inferred_late_closure_wrist_advance_m']==0.
        assert original['declared_rim_inset_m']==contract['rim_inset_m'] and original['closing_load_feedback_gain_m_per_n_s']==contract['grip_gain']
        assert original['inferred_closure_wrist_rise_m']==contract['closure_wrist_rise_m']
        assert original.get('closed_thumb_target_n',3.3)==contract.get('closed_thumb_target_n',3.3)
        assert original['physics_timestep_s']==contract['physics_timestep_s']
        assert bool(original.get('experimental_narrow_rim_margin'))==bool(contract.get('experimental_narrow_rim_margin'))
        record['prerequisite_review_sha256']=sha(run/'review.json');record['status']='waiting_for_correction_checks';save()
        for path,key in [(a.controller_review,'passed'),(a.native_review,'passed_independent_retained_specimen')]:
            review=wait(path)
            if not review[key]:raise RuntimeError('Prerequisite independent check failed: '+str(path))
            assert review['source_trace_sha256']==result['trace_sha256'] and review['source_contract_sha256']==result['contract_sha256']
        record['correction_controller_sha256']=sha(a.controller_review);record['correction_native_sha256']=sha(a.native_review)
        suffix=a.suffix.resolve();native=suffix.with_name(suffix.name+'_replay')
        command('continuous_work_sample_suffix','probe_fresh_sample_approach.py',
            HERE/'analysis/measurement_pickup_work_stance_02',HERE/'analysis/measurement_fresh_stance_observation_01',
            HERE/'analysis/measurement_fresh_stance_rim_memory_01',request,suffix,'--retained-cycle','--sleep-idle-references')
        command('independent_suffix_replay','verify_fresh_sample_suffix.py',suffix,native)
        verified=json.loads((native/'review.json').read_text());assert verified['passed_independent_fresh_sample_suffix']
        record['suffix_independent_review_sha256']=sha(native/'review.json')
        assert sha(request)==record['request_sha256']
        full=a.full_run.resolve();post=full.with_name(full.name+'_delivery')
        command('fresh_pickup_corridor_sample','run_pickup_work_stance.py',
            HERE/'analysis/measurement_prepared_tool_station_01',HERE/'analysis/measurement_pickup_inspection_03',request,full,
            '--sleep-idle-references')
        command('full_run_checks_and_video','postprocess_pickup_transport.py',full,post)
        delivered=json.loads((post/'pipeline.json').read_text());assert delivered['status']=='verified_and_rendered'
        record.update(status='verified_sample_chain_rendered',delivery_pipeline_sha256=sha(post/'pipeline.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise
    save();print(json.dumps(record),flush=True)


if __name__=='__main__':main()
