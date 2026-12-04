"""Wait for one running diagnostic, verify it, and render only if it passes.

The input run and all failed outputs remain intact. This pipeline records
commands and exit codes; it never changes task qualification or publishes a
component as a complete experiment.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from device_contact_scope import sha

HERE=Path(__file__).resolve().parent
VERIFIERS={
    'retained_specimen':('verify_retained_specimen.py','passed_independent_retained_specimen'),
    'specimen':('verify_whole_g1_specimen.py','passed_independent_full_body_probe'),
    'cover':('verify_measurement_cover_push.py','passed_independent_opening_probe'),
    'payload':('verify_groot_payload.py','passed_independent_payload'),
    'reference':('verify_reference_grasp.py','passed_independent_reference_probe'),
    'cover_reference':('verify_cover_reference_sequence.py','passed_independent_cover_reference'),
    'station_step':('verify_station_step.py','passed_independent_station_step')}


def bind_existing_cover_replay(run, source, output):
    """Copy byte-bound evidence of the identical replay, without another run."""
    run,source,output=map(Path,(run,source,output))
    result=json.loads((source/'review.json').read_text())
    if not result['passed_independent_cover_reference']:
        raise ValueError('Delegated replay did not pass')
    for key,file in [('source_contract_sha256','contract.json'),('source_trace_sha256','trace.npz'),
                     ('source_world_sha256','world.xml'),('source_review_sha256','review.json')]:
        if result[key]!=sha(run/file):raise ValueError('Delegated replay is for different evidence: '+file)
    for name,digest in result['source_sha256'].items():
        if Path(name).name!=name or sha(source/name)!=digest:raise ValueError('Changed verifier snapshot')
    output.mkdir(parents=True,exist_ok=False)
    for name in ['review.json',*result['source_sha256']]:shutil.copyfile(source/name,output/name)
    binding=dict(scope='The identical completed native replay is reused; no additional replay or task start is credited',
        original_review=str((source/'review.json').resolve()),review_sha256=sha(source/'review.json'),
        source_trace_sha256=result['source_trace_sha256'],additional_native_replay_executed=False,
        qualified_complete_experiment=False)
    (output/'evidence_binding.json').write_text(json.dumps(binding,indent=2)+'\n')
    return binding


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','replay','video','record']:p.add_argument(n,type=Path)
    p.add_argument('--subject',choices=VERIFIERS,required=True)
    p.add_argument('--existing-replay',action='store_true',help='Wait for an independently started verifier')
    p.add_argument('--component',type=Path,help='Pinned original pickup fixture, required for specimen replay')
    a=p.parse_args()
    if a.subject=='specimen' and a.component is None:p.error('Specimen replay requires --component')
    run,replay,video,record=[getattr(a,n).resolve() for n in ['run','replay','video','record']]
    record.mkdir(parents=True,exist_ok=False)
    (record/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    manifest=dict(scope=__doc__,run=str(run),replay=str(replay),video=str(video),
        subject=a.subject,status='waiting_for_run',commands=[],complete_demo_qualified=False)
    def save():
        (record/'pipeline.json').write_text(json.dumps(manifest,indent=2)+'\n')
    def wait(path):
        while not path.exists():time.sleep(5.)
        return json.loads(path.read_text())
    def command(argv,name):
        manifest['status']=name;save()
        entry=dict(argv=[sys.executable,*map(str,argv)],source_sha256=sha(HERE/argv[0]))
        manifest['commands'].append(entry);save()
        with (record/(name+'.log')).open('w') as log:
            result=subprocess.run(entry['argv'],cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
        entry['exit_code']=result.returncode;save()
        if result.returncode:raise RuntimeError(name+' failed; see its retained log')
    save()
    try:
        source=wait(run/'review.json')
        manifest['source_review_sha256']=sha(run/'review.json')
        source_key='passed_full_body_development_probe' if a.subject=='specimen' else 'passed_development_diagnostic'
        if not source[source_key]:
            raise RuntimeError('Source diagnostic failed; no verification or rendering was credited')
        verifier,key=VERIFIERS[a.subject]
        delegation=run/'independent_replay_delegate.json'
        if delegation.exists() and not a.existing_replay and not (replay/'review.json').exists():
            if a.subject!='cover_reference':raise ValueError('Delegation is only implemented for cover/reference runs')
            request=json.loads(delegation.read_text())
            assert request['source_contract_sha256']==sha(run/'contract.json')
            assert request['source_world_sha256']==sha(run/'world.xml')
            delegated=Path(request['replay_folder']).resolve()
            status_file=Path(request['pipeline_status']).resolve()
            if not delegated.is_relative_to(HERE/'analysis') or not status_file.is_relative_to(HERE/'analysis'):
                raise ValueError('Delegated evidence must remain in this analysis workspace')
            manifest.update(status='waiting_for_delegated_replay',replay_delegation_sha256=sha(delegation));save()
            while not (delegated/'review.json').exists():
                if status_file.exists() and json.loads(status_file.read_text()).get('status')=='failed':
                    raise RuntimeError('The delegated prefix replay failed; inspect its retained evidence')
                time.sleep(5.)
            manifest['reused_native_replay']=bind_existing_cover_replay(run,delegated,replay);save()
        if a.existing_replay:
            manifest['status']='waiting_for_existing_replay';save()
        elif not (replay/'review.json').exists():
            command([verifier,run,a.component.resolve(),replay] if a.subject=='specimen' else [verifier,run,replay],'independent_replay')
        result=wait(replay/'review.json')
        if not result[key]:raise RuntimeError('Independent replay did not pass')
        assert result.get('source_trace_sha256',result.get('trace_sha256'))==sha(run/'trace.npz')
        assert result.get('source_world_sha256',result.get('world_sha256'))==sha(run/'world.xml')
        manifest['independent_review_sha256']=sha(replay/'review.json')
        if video.exists():raise RuntimeError('Video output already exists; preserve it and choose another output')
        command(['render_measurement_probe.py',run,replay,video,'--subject',a.subject,
                 '--azimuth','25','--contact-azimuth','90' if a.subject=='retained_specimen' else '25',
                 '--contact-elevation','-15' if a.subject=='retained_specimen' else '-25'],'render')
        manifest['render_receipt_sha256']=sha(video/'render_receipt.json')
        manifest['status']='verified_and_rendered'
    except Exception as error:
        manifest['status']='failed';manifest['failure']=str(error);save();raise
    save();print(json.dumps(manifest),flush=True)


if __name__=='__main__':main()
