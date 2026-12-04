"""Build an isolated runner revision for the continuous observed-turn component.

Running/queued return-cycle bundles remain untouched. This stage adds a
different, explicitly retained-hover outcome and its native replay checks.
Preparing this runner is not execution, placement, or full-demo acceptance.
"""
import argparse
import json
from pathlib import Path
import shutil

from device_contact_scope import sha


def replace(text,old,new):
    if text.count(old)!=1:raise ValueError('Expected exactly one source anchor: '+old[:100])
    return text.replace(old,new)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);a=p.parse_args()
    source=Path(__file__).resolve().parent;root=a.output.resolve();target=root/'simulation/g1_cooling_demo'
    target.mkdir(parents=True,exist_ok=False)
    originals={}
    for file in source.glob('*.py'):
        shutil.copyfile(file,target/file.name);originals[file.name]=sha(file)
    for file in source.iterdir():
        if file.is_dir() and file.name!='__pycache__':(target/file.name).symlink_to(file,target_is_directory=True)
    for name in ['assets','viewer','docs','tasks']:(root/name).symlink_to(source.parents[1]/name,target_is_directory=True)
    file=target/'run_tool_grasp.py';s=file.read_text()
    s=replace(s,"        actor_module='active_pickup_sample_actor'", "        actor_module='active_pickup_sample_actor'\n        if json.loads(Path(carrying_station_stand).read_text())['sample_approach'].get('observed_flip'):\n            actor_module='active_pickup_flip_actor'")
    s=replace(s,"    if visual:extra_modules.extend(","    if actor_module=='active_pickup_flip_actor':\n        extra_modules.extend(['active_pickup_sample_actor.py','observed_flip_sample_suffix.py',\n            'observed_sample_flip_handoff.py','observed_rim_flip_controller.py','observed_rim_flip_planning.py',\n            'observed_pose_dwell.py','copper_back_observation.py'])\n    if visual:extra_modules.extend(")
    s=replace(s,"    if dex3:plant_modules.extend(['tool_contact_guard.py','sample_cycle_monitor.py','sample_contact_checks.py'])", "    if dex3:plant_modules.extend(['tool_contact_guard.py','sample_cycle_monitor.py','sample_contact_checks.py'])\n    if actor_module=='active_pickup_flip_actor':plant_modules.extend(['retained_flip_outcome.py','ftir_mount_audit.py'])")
    anchor="    if return_base_after_release:\n        run_contract['carry_contract']['empty_hand_base_return']"
    s=replace(s,anchor,"    if actor_module=='active_pickup_flip_actor':\n        flip=prior['carrying_station_stand']['sample_approach']['observed_flip']\n        run_contract['retained_specimen_contract']['observed_flip']=flip\n        run_contract['retained_observed_flip_contract']=dict(request=flip,\n            terminal_stage='retained_hover_above_prepared_glass_supports',minimum_final_hover_dwell_s=.5,\n            maximum_final_face_position_error_m=.001,maximum_final_face_angle_error_rad=.03,\n            original_contact_limits_retained=True,release_required=False,placement_credited=False,complete_demo_qualified=False)\n        run_contract['camera_contract']['additional_capture_phases'].extend(['sample_observed_flip','sample_retained_hover'])\n"+anchor)
    s=replace(s,"        from sample_contact_checks import CachedSampleCycleMonitor as SampleCycleMonitor\n        sample_monitor=", "        from sample_contact_checks import CachedSampleCycleMonitor as SampleCycleMonitor\n        if run_contract.get('retained_observed_flip_contract'):\n            from retained_flip_outcome import RetainedFlipMonitor as SampleCycleMonitor\n        sample_monitor=")
    s=replace(s,"'sample_hover_approach','sample_rim_cycle'} and control_index % 500==0)","'sample_hover_approach','sample_rim_cycle','sample_observed_flip','sample_retained_hover'} and control_index % 500==0)")
    s=replace(s,"                        retained_events = response['events']", "                        retained_events = response['events']\n                        if run_contract.get('retained_observed_flip_contract'):\n                            sample_monitor.set_events(retained_events)")
    s=replace(s,"if not sample_report['passed'] and failure is None:failure='Retained sample cycle did not meet lift/support/return requirements'", "if not sample_report['passed'] and failure is None:\n            failure=('Retained sample turn did not meet its observed-hover outcome' if run_contract.get('retained_observed_flip_contract')\n                     else 'Retained sample cycle did not meet lift/support/return requirements')")
    file.write_text(s)
    file=target/'verify_tool_grasp.py';s=file.read_text()
    s=replace(s,"    cycle_contract=contract.get('retained_specimen_contract');cycle_marks=[]", "    cycle_contract=contract.get('retained_specimen_contract');cycle_marks=[]\n    flip_contract=contract.get('retained_observed_flip_contract');flip_monitor=None;flip_failure=None")
    s=replace(s,"    period_changes={0:dt};period_records=[]", "    if flip_contract:\n        from retained_flip_outcome import RetainedFlipMonitor\n        assert sha(folder/'source_snapshot/retained_flip_outcome.py')==sha(Path(__file__).with_name('retained_flip_outcome.py'))\n        flip_monitor=RetainedFlipMonitor(m,d,tool,allowed,cycle_contract)\n        flip_monitor.set_events(carry_events)\n    period_changes={0:dt};period_records=[]")
    s=replace(s,"        d.ctrl[:] = trace['ctrl'][i]; mujoco.mj_step(m, d)", "        d.ctrl[:] = trace['ctrl'][i]; mujoco.mj_step(m, d)\n        if flip_monitor is not None and trace['time'][i]>=cycle_begin:\n            problem=flip_monitor.update(d,float(trace['time'][i]),cycle_begin)\n            if problem is not None and flip_failure is None:flip_failure=problem")
    s=replace(s,"            if cycle_contract['request'].get('load_gated_release'):","            if cycle_contract['request'].get('load_gated_release') and not flip_contract:")
    anchor="    if device_review is not None:\n        checks['only_robot_motor_commands']"
    s=replace(s,anchor,"    flip_review=None\n    if flip_monitor is not None:\n        # Retained hover has its own outcome; returning/releasing has not occurred.\n        for key in ['original_coupon_returned_to_support','original_coupon_return_position',\n                    'sample_cycle_duration','sample_level_and_return_observed','held_sample_observations_from_native_frames']:\n            checks.pop(key,None)\n        flip_review=flip_monitor.report(d)\n        checks.update({'turn_'+key:value for key,value in flip_review['checks'].items()})\n        checks['turn_native_step_checks']=flip_failure is None\n        observations=[e for e in carry_events if (e.get('kind')=='sensor_based_held_sample_observation' and e.get('phase')=='level'\n            or e.get('kind')=='sensor_based_copper_back_observation') and e.get('accepted')]\n        checks['turn_observations_from_native_frames']=len(observations)==2 and all(any(abs(t-e['time_s'])<1e-8 for t in sample_frame_times) for e in observations)\n"+anchor)
    s=replace(s,"    if contract.get('integration_period_schedule'):report['replayed_integration_period_transitions']=period_records", "    if flip_review is not None:report['retained_observed_turn_metrics']=flip_review\n    if contract.get('integration_period_schedule'):report['replayed_integration_period_transitions']=period_records")
    s=replace(s,"    if carrying:\n        report.update(qualified_carry=False", "    if flip_contract:\n        report.update(scope='Independent continuous tool pickup, laboratory transport, sample lift and observed turn ending in retained hover.',\n            sample_release_evaluated=False,placement_qualified=False,qualified_complete_experiment=False)\n    if carrying:\n        report.update(qualified_carry=False")
    file.write_text(s)
    file=target/'run_flat_sample_chain.py';s=file.read_text()
    s=replace(s,"    if a.tip_response_time is not None:kwargs['sample_tip_response_time']=a.tip_response_time", "    if selected['sample_approach'].get('observed_flip'):\n        kwargs['duration']+=60.\n        if duration_basis is not None:\n            duration_basis['selected_upper_bound_s']=kwargs['duration']\n            duration_basis['retained_turn_upper_bound_added_s']=60.\n    if a.tip_response_time is not None:kwargs['sample_tip_response_time']=a.tip_response_time")
    file.write_text(s)
    for name in ['run_tool_grasp.py','verify_tool_grasp.py','run_flat_sample_chain.py']:
        compile((target/name).read_bytes(),str(target/name),'exec')
    selected={file.name:sha(file) for file in target.glob('*.py')}
    report=dict(scope=__doc__,source=str(source),stage=str(target),source_sha256=originals,selected_sha256=selected,
        changed_modules=[name for name in originals if originals[name]!=selected[name]],
        current_running_sources_modified=False,prepared=False,executed=False,complete_demo_qualified=False)
    (root/'source_manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(stage=str(target),changed=report['changed_modules'],copied_python_modules=len(selected))),flush=True)


if __name__=='__main__':main()
