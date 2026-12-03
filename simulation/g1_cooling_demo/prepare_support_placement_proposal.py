"""Bind an experimental placement proposal to its component and camera checks."""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['fixture_x','fixture_y','precision','image_gate','recipe','output']:p.add_argument(name,type=Path)
    p.add_argument('--additional-fixtures',type=Path,nargs='*',default=[])
    a=p.parse_args();records={};selected=[]
    extra=[]
    for i,folder in enumerate(a.additional_fixtures):
        path=folder/'review.json';r=json.loads(path.read_text())
        assert r['component_complete'] and all(r['unchanged_parameter_checks'].values())
        assert r['source_recipe_sha256']==sha(a.recipe) and not r['original_limits_changed']
        extra.extend(r['rows']);records['additional_fixture_'+str(i)]=dict(path=str(path.resolve()),sha256=sha(path))
    for axis,folder in [('x',a.fixture_x),('y',a.fixture_y)]:
        path=folder/'review.json';r=json.loads(path.read_text())
        assert r['component_complete'] and all(r['unchanged_parameter_checks'].values())
        assert r['source_recipe_sha256']==sha(a.recipe) and not r['original_limits_changed']
        for gap in [0.,.00001,.00002]:
            for tilt in [-.0003,0.,.0003]:
                row=next(row for row in r['rows']+extra if row['initial_clearance_m']==gap and row['initial_tilt_rad']==tilt and row['initial_tilt_axis']==axis)
                assert row['initial_tilt_axis']==axis and row['passed_component']
                assert row['initial_penetration_m']<=.00002
                selected.append(row)
        records['fixture_'+axis]=dict(path=str(path.resolve()),sha256=sha(path))
    for key,folder in [('precision',a.precision),('image_gate',a.image_gate)]:
        path=folder/'review.json';r=json.loads(path.read_text());assert r['passed']
        records[key]=dict(path=str(path.resolve()),sha256=sha(path))
    request=dict(schema_version='sciencegym.observed_support_placement.v1',
        source_recipe_sha256=sha(a.recipe),release_clearance_m=.00001,
        own_wrist_position_tolerance_m=.00001,own_wrist_angle_tolerance_rad=.0001,
        known_specimen_mass_kg=.0022191480495653924,
        mass_basis='Original declared specimen model: copper geometry plus coating; not a hardware weighing.',
        force_search=dict(stop_at_half_specimen_weight_unloading=True,stationary_baseline_seconds=.5,
            candidate_hold_seconds=.5,minimum_sustained_unloading_seconds=.2,
            maximum_search_below_nominal_plane_m=.0003,step_m=.00005,step_seconds=1.,
            native_support_identity_input=False,force_trigger_requires_native_validation=True),
        selected_fixture_cases=len(selected),maximum_selected_fixture_penetration_m=max(r['maximum_penetration_m'] for r in selected),
        fixture_release_gap_range_m=[0.,.00002],fixture_tilt_envelope_rad=.0003,
        retire_and_inspect=dict(clear_rim_m=.004,raise_m=.02,outward_m=.04,lateral_m=-.06,
            fresh_stable_images_required=2),
        source_paper_reported_motion=False,basis='Robot-specific reconstruction using public RGB-D, own wrist state and the original motor-load observer.',
        evidence=records,physical_robot_release_qualified=False,complete_demo_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/'request.json').write_text(json.dumps(request,indent=2)+'\n')
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed_preparation=True,request_sha256=sha(a.output/'request.json'),
        source_sha256=sha(__file__),selected_fixture_cases=len(selected),physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
