"""Check lateral-route correction, deadbands and original command limits."""
import argparse
import json
from pathlib import Path

import numpy as np

from carry_lateral_feedback import corrected_command
from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    out=parser.parse_args().output;out.mkdir(parents=True,exist_ok=False)
    heading=np.pi/2;start=np.array([.2,0.]);original=np.array([.1,.001,.07])
    goal=dict(xy_m=[0.,7.],yaw_rad=heading,speed_m_s=.1)
    long=corrected_command(original,dict(goal,lateral_position_gain_per_s=.8),start,heading,'translate')
    near=corrected_command(original,dict(goal,xy_m=[0.,1.],lateral_position_gain_per_s=.8),start,heading,'translate')
    checks=dict(no_option_preserves_command=np.array_equal(corrected_command(original,goal,start,heading,'translate'),original),
        long_corridor_does_not_dilute_lateral_correction=abs(long[1]-near[1])<1e-12,
        corrects_toward_centerline=long[1]>0.,yaw_command_unchanged=long[2]==original[2],
        settling_unchanged=np.array_equal(corrected_command(original,dict(goal,lateral_position_gain_per_s=.8),start,heading,'settle'),original),
        turning_unchanged=np.array_equal(corrected_command(original,dict(goal,lateral_position_gain_per_s=.8),start,heading+.3,'translate'),original))
    maximum=0.
    for x in np.linspace(-2.,2.,9):
        for y in np.linspace(-8.,8.,9):
            for speed in [.065,.1,.15]:
                q=corrected_command(original,dict(goal,speed_m_s=speed,lateral_position_gain_per_s=.8),[x,y],heading,'translate')
                maximum=max(maximum,float(np.linalg.norm(q[:2])-speed))
    checks['bounded_route_speed']=maximum<1e-12
    for gain in [float('nan'),.2,1.4]:
        try:
            corrected_command(original,dict(goal,lateral_position_gain_per_s=gain),start,heading,'translate')
            checks['invalid_gain_rejected']=False;break
        except ValueError:checks['invalid_gain_rejected']=True
    checks={k:bool(v) for k,v in checks.items()}
    sources={}
    for name in [Path(__file__).name,'carry_lateral_feedback.py']:
        path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());sources[name]=sha(path)
    report=dict(scope=__doc__,checks=checks,passed=all(checks.values()),
        long_goal_command=long.tolist(),short_goal_command=near.tolist(),source_sha256=sources,
        physical_execution=False,qualified_route=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
