"""Run a fresh mapped corridor only after entry and preparation checks pass.

The initialized entry is a prerequisite, not evidence for preceding continuity.
The fresh episode retains the original plant, initial state and acceptance.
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
    parser=argparse.ArgumentParser(description=__doc__)
    names=['entry_delivery','preparation','actor_start','entry_boundary','source','station',
           'arguments','equipment_map','tool_run','run','output']
    for name in names:parser.add_argument(name,type=Path)
    args=parser.parse_args();paths={n:getattr(args,n).resolve() for n in names}
    prep=paths['preparation'];out=paths['output']
    proof=prep.with_name(prep.name+'_inputs')/'preparation_review.json'
    prepared=json.loads(proof.read_text());contract=json.loads((prep/'contract.json').read_text())
    assert prepared['passed_preparation'] and prepared['prepared_only'] and all(prepared['checks'].values())
    assert sha(prep/'contract.json')==prepared['contract_sha256']
    isolated=json.loads((prep/'actor_isolation.json').read_text());assert isolated['passed']
    source_names=set(isolated['source_modules'])|{
        'run_mapped_flat_tool_corridor.py','run_tool_grasp.py','isolation.py',
        'public_equipment_map_boundary.py','build_public_static_equipment_map.py',
        'postprocess_pickup_transport.py','verify_tool_grasp.py','verify_dex3_limits.py',
        'render_tool_grasp.py','laboratory_actuation.py','tool_contact_guard.py',
        'tweezer_material_endpoints.py'}
    sources={n:sha(HERE/n) for n in source_names}
    for name in isolated['source_modules']:
        assert sources[name]==sha(prep/'actor_bundle/code'/name),name
    out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_station_entry_review',
        paths={k:str(v) for k,v in paths.items()},source_sha256=sources,
        preparation_review_sha256=sha(proof),commands=[],qualified_complete_experiment=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    def command(stage,script,*arguments):
        for name,digest in sources.items():
            if sha(HERE/name)!=digest:raise RuntimeError('Queued source changed: '+name)
        record['status']=stage
        item=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,arguments)],source_sha256=sha(HERE/script))
        record['commands'].append(item);save()
        with (out/(stage+'.log')).open('w') as log:
            child=subprocess.Popen(item['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            item['pid']=child.pid;save();item['exit_code']=child.wait();save()
        if item['exit_code']:raise RuntimeError(stage+' failed; all evidence retained')
    save()
    try:
        for key in ['actor_start','entry_boundary']:
            path=paths[key]/'review.json';review=json.loads(path.read_text())
            assert review['passed'] and all(review['checks'].values())
            assert review['preparation_contract_sha256']==sha(prep/'contract.json')
            record[key+'_review_sha256']=sha(path)
        path=paths['entry_delivery']/'pipeline.json'
        while True:
            entry=json.loads(path.read_text())
            if entry['status']=='failed':raise RuntimeError('Station-entry prerequisite failed')
            if entry['status']=='verified_initialized_station_entry':break
            time.sleep(5.)
        entry_run=Path(entry['run'])
        for name in ['physical_review','controller_replay']:
            report=entry_run/(name+'.json');review=json.loads(report.read_text())
            assert review['passed'] and sha(report)==entry[name+'_sha256']
            assert review['source_contract_sha256']==sha(entry_run/'contract.json')
        assert sha(paths['source']/'contract.json')==prepared['source_contract_sha256']
        assert sha(paths['arguments'])==prepared['source_arguments_sha256']
        assert sha(paths['equipment_map']/'review.json')==prepared['equipment_manifest_sha256']
        assert sha(paths['station']/'contract.json')==contract['station_contract_sha256']
        for name,digest in prepared['prior_tool_component_reviews'].items():assert sha(paths['tool_run']/name)==digest
        record['entry_delivery_sha256']=sha(path);save()
        command('fresh_mapped_flat_tool_corridor','run_mapped_flat_tool_corridor.py',
            *[paths[n] for n in ['source','station','arguments','equipment_map','tool_run','run']])
        actual=json.loads((paths['run']/'contract.json').read_text())
        for key in ['model_sha256','controller_prior_sha256','physical_acceptance','initial_qpos','initial_qvel']:
            assert actual[key]==contract[key],key
        delivery=paths['run'].with_name(paths['run'].name+'_delivery')
        command('independent_checks_and_video','postprocess_pickup_transport.py',paths['run'],delivery)
        assert json.loads((delivery/'pipeline.json').read_text())['status']=='verified_and_rendered'
        record.update(status='verified_and_rendered',delivery=str(delivery),delivery_sha256=sha(delivery/'pipeline.json'))
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']!='verified_and_rendered':raise SystemExit(1)


if __name__=='__main__':main()
