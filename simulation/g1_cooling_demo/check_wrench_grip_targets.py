"""Check wrench targets against recorded geometry and complete retreat timing."""
import argparse
import json
from pathlib import Path

import numpy as np

from adaptive_cycle_completion import CompletionAfterRetreat
from device_contact_scope import sha
from wrench_balanced_grip import balanced_wrench_targets


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('diagnostic',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    records=json.loads(a.diagnostic.read_text())['records'];checks={};signs=np.array([1.,-1.,-1.])
    for i,row in enumerate(records):
        x=np.array(row['finger_points_in_tool_frame_m'])[:,0]
        target=balanced_wrench_targets(x,row['desired_net_n'],row['desired_moment_nm'],1.85)
        checks['force_and_moment_preserved_'+str(i)]=bool(abs(target@signs-row['desired_net_n'])<1e-12 and abs(target@(x*signs)-row['desired_moment_nm'])<1e-12)
        checks['original_mean_squeeze_'+str(i)]=bool(abs(sum(target)*.5-1.85)<1e-12)
    for name,x,net,moment in [('outside_span',[.1,-.02,.02],0.,0.),('coincident',[0.,0.,0.],0.,0.),
        ('nan',[np.nan,-.02,.02],0.,0.),('unsafe_load',[0.,-.02,.02],10.,0.)]:
        try:balanced_wrench_targets(x,net,moment,1.85)
        except ValueError:checks[name+'_rejected']=True
        else:checks[name+'_rejected']=False
    class ClockOnly:
        def torque(self,packet):
            self.finished=packet['time_s']>=self.duration-1e-8
            return [1.,2.,3.]
        def schedule(self):return dict(end=self.duration)
    class Trial(CompletionAfterRetreat,ClockOnly):pass
    trial=Trial();trial.duration=82.;trial.release_time=None;trial.lift_time=24.;trial.finished=False
    command=trial.torque({'time_s':30.})
    checks['release_gate_required']=trial.duration==82. and not trial.finished
    trial.release_time=31.;trial.torque({'time_s':38.})
    checks['all_retreat_and_settling_retained']=trial.duration==45. and not trial.finished
    trial.torque({'time_s':44.999});checks['no_early_finish']=not trial.finished
    checks['command_unchanged']=trial.torque({'time_s':45.})==command
    checks['finish_after_complete_settling']=trial.finished
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,source_diagnostic_sha256=sha(a.diagnostic),
        grip_source_sha256=sha(Path(__file__).with_name('wrench_balanced_grip.py')),
        completion_source_sha256=sha(Path(__file__).with_name('adaptive_cycle_completion.py')),
        check_source_sha256=sha(Path(__file__)),physical_execution_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
