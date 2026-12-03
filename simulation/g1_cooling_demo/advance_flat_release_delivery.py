"""Run a fresh flat-tool attempt only after the exact-state release test passes.

The diagnostic never supplies initial states to the fresh attempt. Failed
prerequisites stop the pipeline. Independent checks and rendering use the
existing flat-tool delivery gate, with no task or paper qualification transfer.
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
    for name in ['diagnostic','preparation','station','reference','run','actuation','delivery','output']:
        p.add_argument(name,type=Path)
    a=p.parse_args();paths={n:getattr(a,n).resolve() for n in vars(a)};out=paths['output']
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    prep=paths['preparation'];c=json.loads((prep/'contract.json').read_text())
    isolation=json.loads((prep/'actor_isolation.json').read_text())
    sources=set(isolation['source_modules'])|{'run_flat_tool_trial.py','run_tool_grasp.py',
        'postprocess_flat_tool.py','verify_tool_grasp.py','verify_dex3_limits.py',
        'evaluate_tool_actuation_recording.py','tweezer_material_endpoints.py','render_tool_grasp.py',
        'laboratory_actuation.py','tool_contact_guard.py'}
    sources={n:sha(HERE/n) for n in sources}
    record=dict(scope=__doc__,status='waiting_for_release_diagnostic',paths={k:str(v) for k,v in paths.items()},
        source_sha256=sources,preparation_contract_sha256=sha(prep/'contract.json'),
        station_contract_sha256=sha(paths['station']/'contract.json'),commands=[],complete_demo_qualified=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    def command(stage,script,*args):
        for name,digest in sources.items():
            if sha(HERE/name)!=digest:raise RuntimeError('Queued source changed: '+name)
        record['status']=stage
        entry=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)],source_sha256=sha(HERE/script))
        record['commands'].append(entry);save()
        with (out/(stage+'.log')).open('w') as log:
            process=subprocess.Popen(entry['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            entry['pid']=process.pid;save();entry['exit_code']=process.wait();save()
        if entry['exit_code']:raise RuntimeError(stage+' failed; evidence retained')
    save()
    try:
        path=paths['diagnostic']/'result.json'
        while not path.exists():time.sleep(5.)
        result=json.loads(path.read_text())
        assert result['actor_contract_sha256']==record['preparation_contract_sha256']
        required=dict(no_runtime_failure=result['failure'] is None,finished=result.get('last_phase')=='finished',
            exact_controller_prefix=result.get('maximum_prefix_response_error')==0.,
            exact_native_checkpoint=bool(result.get('exact_native_checkpoint')),
            exact_native_lowering=result.get('native_before_release_maximum_error')==0.,
            hand_tray_bound=result.get('native_hand_tray_contacts',{}).get('within_penetration_bound') is True)
        record.update(diagnostic_result_sha256=sha(path),diagnostic_checks=required);save()
        if not all(required.values()):raise RuntimeError('Release diagnostic did not pass every prerequisite')
        prior=json.loads((prep/'policy_source/tool_prior.json').read_text())
        release_flags=[]
        if prior.get('release_preserve_posture'):release_flags.append('--release-preserve-posture')
        if 'release_driver_openings_rad' in prior:
            release_flags.extend(['--release-driver-openings',*prior['release_driver_openings_rad']])
        if not release_flags:raise ValueError('No declared release correction in preparation')
        assert sha(paths['station']/'contract.json')==record['station_contract_sha256']
        assert c['station_contract_sha256']==record['station_contract_sha256']
        command('fresh_visual_pickup_release','run_flat_tool_trial.py',paths['station'],paths['reference'],paths['run'],
                *release_flags)
        assert sha(paths['run']/'policy_source/tool_prior.json')==c['controller_prior_sha256']
        fresh=json.loads((paths['run']/'contract.json').read_text())
        assert fresh['model_sha256']==c['model_sha256'] and fresh['physical_acceptance']==c['physical_acceptance']
        command('independent_checks_and_video','postprocess_flat_tool.py',paths['run'],paths['actuation'],paths['delivery'])
        delivered=json.loads((paths['delivery']/'pipeline.json').read_text())
        assert delivered['status']=='verified_and_rendered'
        record.update(status='verified_and_rendered',delivery_sha256=sha(paths['delivery']/'pipeline.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']!='verified_and_rendered':raise SystemExit(1)


if __name__=='__main__':main()
