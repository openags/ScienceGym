"""Audit the declared arm-entry interval between coarse and precise arrival.

The original contact, motor, retention and state replay checks still apply to
every step. This only distinguishes the added 16 s arm action from an idle gap.
"""
import math


def handoff_checks(contract,events,coarse_end,arrival_start):
    goal=contract['carrying_station_arrival_contract']['request']
    if not goal.get('prepare_carried_arm_entry',False):
        return dict(depth_station_handoff_after_carry=coarse_end<=arrival_start<=coarse_end+.25)
    marks=[e for e in events if e.get('kind')=='sensor_based_station_entry_arm_plan']
    checks=dict(one_sensor_entry_arm_plan=len(marks)==1,
        entry_fixed_equipment_map_declared=bool(contract.get('public_static_equipment_map',{}).get('fixed_transforms_checked_against_this_plant')))
    if len(marks)!=1:
        checks['depth_station_handoff_after_carry']=False;return checks
    mark=marks[0];plan=mark.get('plan',{});begin=mark.get('time_s',float('nan'))
    elapsed=arrival_start-begin
    checks.update(entry_started_after_coarse_arrival=math.isfinite(begin) and coarse_end<=begin<=coarse_end+.25,
        entry_handoff_no_reset=mark.get('plant_reset') is False and mark.get('object_pose_input') is False,
        entry_depth_localization_accepted=mark.get('localization',{}).get('registration',{}).get('accepted') is True)
    if plan.get('required') is True:
        selected=plan.get('selected') or {};route=selected.get('route_sweep',{});paths=selected.get('arm_path_checks',[])
        checks.update(entry_baseline_rejected=plan.get('baseline',{}).get('passed') is False,
            entry_path_screened=bool(paths) and all(p.get('passed') is True and p.get('states')==61 for p in paths),
            entry_route_sweep_passed=route.get('passed') is True and bool(route.get('states')) and
                all(p.get('passed') is True for p in route['states']),
            entry_motion_and_depth_wait_bounded=16.-.002<=elapsed<=16.5+.002)
    elif plan.get('required') is False:
        checks.update(entry_baseline_clear=plan.get('baseline',{}).get('passed') is True and plan.get('selected') is None,
            entry_without_arm_delay=0.<=elapsed<=.25)
    else:checks['entry_plan_declared']=False
    checks['depth_station_handoff_after_carry']=all(checks.values())
    return checks
