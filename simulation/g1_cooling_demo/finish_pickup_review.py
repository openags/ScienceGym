"""Finish a repaired pickup review without rewriting failed pipeline evidence."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','previous_pipeline','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--physics-report',required=True)
    a=parser.parse_args()
    if Path(a.physics_report).name!=a.physics_report or not a.physics_report.endswith('.json'):
        parser.error('Expected a local JSON report filename')
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(status='waiting_for_independent_physics',run=str(a.run.resolve()),
                previous_pipeline=str(a.previous_pipeline.resolve()),physics_report=a.physics_report,
                complete_demo_qualified=False)
    def save():(a.output/'continuation.json').write_text(json.dumps(record,indent=2)+'\n')
    save()
    try:
        while not (a.run/a.physics_report).exists():time.sleep(5.)
        physics=json.loads((a.run/a.physics_report).read_text())
        record['physics_report_sha256']=sha(a.run/a.physics_report)
        if not physics['passed']:raise RuntimeError('Repaired independent physics review failed')
        previous=json.loads((a.previous_pipeline/'pipeline.json').read_text())
        if previous['status'] not in {'failed','verified_and_rendered'}:
            raise RuntimeError('Previous pipeline must finish before reusing its completed checks')
        command=[sys.executable,str(Path(__file__).with_name('postprocess_pickup_transport.py')),
                 str(a.run),str(a.output/'postprocess'),'--reuse-reports-from',str(a.previous_pipeline),
                 '--physics-report',a.physics_report]
        record.update(status='postprocess',command=command);save()
        with (a.output/'postprocess.log').open('w') as log:
            result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError('Final postprocessing failed; see preserved log')
        record.update(status='verified_and_rendered',pipeline_sha256=sha(a.output/'postprocess/pipeline.json'));save()
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise


if __name__=='__main__':main()
