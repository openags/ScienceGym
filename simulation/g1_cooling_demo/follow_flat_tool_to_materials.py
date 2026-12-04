"""Advance the accepted flat-tool component into a fresh corridor/work-stance run.

Wait for the new tool's own independent delivery gate, validate the prepared
candidate and unchanged sources, execute the new route, then independently
review and render it. Neither component qualifies a complete paper experiment.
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
    for n in ['tool_delivery','preparation','carry_reference','station','run','output']:p.add_argument(n,type=Path)
    a=p.parse_args();paths={n:getattr(a,n).resolve() for n in vars(a)};out=paths['output']
    prep=paths['preparation'];proof=prep.with_name(prep.name+'_inputs')/'preparation_review.json'
    prepared=json.loads(proof.read_text());assert prepared['passed_preparation'] and prepared['prepared_only']
    c=json.loads((prep/'contract.json').read_text());assert sha(prep/'contract.json')==prepared['contract_sha256']
    prior=json.loads((prep/'policy_source/tool_prior.json').read_text())
    assert sha(prep/'policy_source/tool_prior.json')==c['controller_prior_sha256']
    isolated=json.loads((prep/'actor_isolation.json').read_text());assert isolated['passed']
    source_names=set(isolated['source_modules'])|{'run_flat_tool_corridor.py','run_tool_grasp.py',
        'postprocess_pickup_transport.py','verify_tool_grasp.py','verify_dex3_limits.py','render_tool_grasp.py',
        'laboratory_actuation.py','tool_contact_guard.py','tweezer_material_endpoints.py'}
    sources={n:sha(HERE/n) for n in source_names}
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_flat_tool_delivery',paths={k:str(v) for k,v in paths.items()},
        preparation_review_sha256=sha(proof),source_sha256=sources,commands=[],qualified_complete_experiment=False)
    def save():
        temporary=out/'pipeline.tmp';temporary.write_text(json.dumps(record,indent=2)+'\n');temporary.replace(out/'pipeline.json')
    def command(stage,script,*args):
        for n,digest in sources.items():
            if sha(HERE/n)!=digest:raise RuntimeError('Queued source changed: '+n)
        record['status']=stage
        item=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)],source_sha256=sha(HERE/script))
        record['commands'].append(item);save()
        with (out/(stage+'.log')).open('w') as log:
            child=subprocess.Popen(item['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            item['pid']=child.pid;save();item['exit_code']=child.wait();save()
        if item['exit_code']:raise RuntimeError(stage+' failed; all evidence retained')
    save()
    try:
        path=paths['tool_delivery']/'pipeline.json'
        while True:
            delivered=json.loads(path.read_text())
            if delivered['status']=='failed':raise RuntimeError('Flat-tool delivery prerequisite failed')
            if delivered['status']=='verified_and_rendered':break
            time.sleep(5.)
        tool=Path(delivered['run']);stroke=Path(delivered['actuation_review']).parent
        assert sha(tool/'contract.json')==prepared['tool_reference_contract_sha256']
        assert sha(paths['carry_reference']/'contract.json')==prepared['carry_reference_contract_sha256']
        assert sha(paths['station']/'contract.json')==c['station_contract_sha256']
        record['tool_delivery_sha256']=sha(path);save()
        raise_flags=['--carry-raise-height',prior.get('carry_raise_height_m',.05)]
        if prior.get('carry_constrained_raise',False):raise_flags.append('--carry-constrained-raise')
        raise_flags.extend(['--carry-thumb-force',prior['carry_hold_force_proxy_n'][0]])
        alignment=prior.get('groot_loaded_transport',{}).get('arm_alignment')
        if alignment is not None:
            path=out/'arm_alignment.json';path.write_text(json.dumps(alignment,indent=2)+'\n')
            raise_flags.extend(['--groot-arm-alignment',path])
        solver=c.get('contact_solver_revision',{}).get('selected_option_attributes',{})
        if 'noslip_iterations' in solver:
            raise_flags.extend(['--contact-noslip-iterations',int(solver['noslip_iterations'])])
        route=prior.get('groot_loaded_transport',{}).get('navigation_request',[])
        if len(route)>=3 and route[2].get('lateral_position_gain_per_s') is not None:
            raise_flags.extend(['--corridor-lateral-gain',route[2]['lateral_position_gain_per_s']])
            raise_flags.extend(['--corridor-timeout',route[2]['timeout_s']])
        command('fresh_flat_tool_corridor','run_flat_tool_corridor.py',paths['station'],tool,stroke,
                paths['carry_reference'],paths['run'],*raise_flags)
        actual=json.loads((paths['run']/'contract.json').read_text())
        assert actual['controller_prior_sha256']==c['controller_prior_sha256']
        assert actual['model_sha256']==c['model_sha256'] and actual['physical_acceptance']==c['physical_acceptance']
        delivery=paths['run'].with_name(paths['run'].name+'_delivery')
        command('independent_checks_and_video','postprocess_pickup_transport.py',paths['run'],delivery)
        check=json.loads((delivery/'pipeline.json').read_text());assert check['status']=='verified_and_rendered'
        record.update(status='verified_and_rendered',delivery=str(delivery),delivery_sha256=sha(delivery/'pipeline.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']!='verified_and_rendered':raise SystemExit(1)


if __name__=='__main__':main()
