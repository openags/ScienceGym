"""Automatic Dual-Mode Deployment Allocator (`all_mobile` vs `hybrid_workcell`).

Given ANY executable `PaperTaskSpec` and its `LabSceneIR`, compiles two realistic laboratory
automation paradigms for head-to-head benchmark evaluation:

  1. `all_mobile`:
     A single flexible mobile / humanoid robot (`mobile_0`: `mobile_manipulator`,
     `wheeled_humanoid`, or `legged_humanoid`) executes the entire long-horizon protocol
     across all laboratory benches.

  2. `hybrid_workcell`:
     Automatically analyzes each station's instruments and manipulation density to bolt
     1..N fixed-base articulated arms (`fixed_arm` Franka Emika Panda, mounted on rear
     workcell pedestals facing -Y across their benches) at structured high-throughput
     stations, while pairing them with 1 flexible mobile / humanoid robot (`mobile_0`)
     operating along the front laboratory aisle (+Y) for flexible stations and all
     cross-station sample transfers via explicit front-edge Handoff Bay Pads!
"""
from __future__ import annotations

import copy
import math
from typing import Any

from sciencegym.schema.lab_scene import LabSceneIR, RobotPlacementIR
from sciencegym.schema.task_spec import BranchSpec, OperationSpec, PaperTaskSpec, SkillStep

# Structured benchtop instruments well-suited to dedicated fixed-arm workcell tending
FIXED_WORKCELL_DEVICES: set[str] = {
    'pipetting_station',
    'ftir_spectrometer',
    'uv_vis_spectrometer',
    'raman_spectrometer',
    'xrd_diffractometer',
    'plate_reader',
    'nmr_spectrometer',
    'pcr_thermocycler',
    'incubator',
    'centrifuge',
    'hotplate_stirrer',
    'analytical_balance',
    'fume_hood_reactor',
    'microfluidic_pump',
    'vacuum_oven',
    'tube_furnace',
    'spin_coater',
    'sputter_evaporator',
    'hplc_chromatograph',
    'tensile_tester',
    'cleaning_bath',
    'fabrication_station',
}

# Open / flexible / non-standard stations naturally left to a flexible mobile or humanoid robot
FLEXIBLE_MOBILE_DEVICES: set[str] = {
    'outdoor_test_rig',
    'optical_microscope',
    'electron_microscope',
    'afm_microscope',
    'glovebox',
    'potentiostat_cell',
    'optical_bench',
    'electrical_prober',
    'acoustic_rig',
    'cryostat_stage',
    'storage_workbench',
}


def _station_requires_bimanual(spec: PaperTaskSpec, station_id: str) -> bool:
    """Detect whether any operation at `station_id` holds >1 object simultaneously (needs 2-arm robot)."""
    for op in spec.operations:
        if op.station_id != station_id:
            continue
        held: set[str] = set()
        for sk in op.skills:
            if sk.skill in {'pick', 'unmount'}:
                oid = sk.args.get('object_id')
                if oid:
                    held.add(oid)
                if len(held) > 1:
                    return True
            elif sk.skill in {'place', 'mount'}:
                oid = sk.args.get('object_id')
                held.discard(oid)
    return False


def _select_fixed_workcell_stations(
    spec: PaperTaskSpec,
    branch: BranchSpec,
    *,
    max_fixed_arms: int = 2,
) -> list[str]:
    """Score stations and select 1..max_fixed_arms structured stations for dedicated fixed Franka arms."""
    op_map = spec.operation_map()
    branch_ops = [op_map[oid] for oid in branch.operation_ids if oid in op_map]

    station_devs: dict[str, list[str]] = {st: [] for st in spec.stations}
    for dev_id, st in spec.device_stations.items():
        station_devs.setdefault(st, []).append(spec.device_types[dev_id])

    scores: list[tuple[float, int, str]] = []
    for idx, st in enumerate(spec.stations):
        if _station_requires_bimanual(spec, st):
            continue
        dtypes = station_devs.get(st, [])
        n_fixed_dev = sum(1 for dt in dtypes if dt in FIXED_WORKCELL_DEVICES)
        n_flex_dev = sum(1 for dt in dtypes if dt in FLEXIBLE_MOBILE_DEVICES and dt != 'storage_workbench')
        if n_fixed_dev == 0:
            continue
        local_ops = [op for op in branch_ops if op.station_id == st]
        local_skills = sum(len(op.skills) for op in local_ops)
        has_liquid = any(
            sk.skill in {'change_tip', 'aspirate', 'dispense'}
            for op in local_ops for sk in op.skills
        )
        # Prioritize dense, structured benchtop stations (pipetting/FTIR/balance/centrifuge/Instron)
        score = (
            2.5 * n_fixed_dev
            - 1.8 * n_flex_dev
            + 0.15 * local_skills
            + (3.0 if has_liquid else 0.0)
        )
        if score > 0.0:
            scores.append((score, -idx, st))

    scores.sort(reverse=True)
    # In multi-station labs, leave at least 1 flexible station for the mobile/humanoid robot if possible
    limit = min(max_fixed_arms, max(1, len(spec.stations) - 1)) if len(spec.stations) >= 2 else 1
    chosen = [st for _, _, st in scores[:limit]]
    return chosen


def _next_destination_station(
    skills: list[SkillStep],
    start_idx: int,
    object_id: str,
    device_stations: dict[str, str],
    default_station: str,
) -> str:
    """Look ahead from a `pick(object_id)` to determine whether it stays local or transfers cross-station."""
    for sk in skills[start_idx + 1:]:
        if sk.skill == 'mount' and sk.args.get('object_id') == object_id:
            did = sk.args.get('device_id')
            return device_stations.get(did, default_station)
        if sk.skill == 'place' and sk.args.get('object_id') == object_id:
            return sk.args.get('station_id', default_station)
    return default_station


def allocate_deployment(
    spec: PaperTaskSpec,
    scene_ir: LabSceneIR,
    *,
    deployment_mode: str = 'all_mobile',
    mobile_embodiment: str = 'wheeled_humanoid',
    branch_id: str | None = None,
    max_fixed_arms: int = 2,
) -> tuple[PaperTaskSpec, LabSceneIR, dict[str, Any]]:
    """Compile a PaperTaskSpec + LabSceneIR into `all_mobile` or `hybrid_workcell` multi-robot deployment.

    Returns `(routed_spec, multi_robot_scene_ir, plan_summary)`.
    Does not mutate the caller's input objects.
    """
    new_spec = copy.deepcopy(spec)
    new_scene = copy.deepcopy(scene_ir)
    branch = new_spec.get_branch(branch_id)
    bmap = new_scene.bench_map()
    bench_top_z = (new_scene.benches[0].position_m[2] + new_scene.benches[0].size_m[2] * 0.5) if new_scene.benches else 0.78

    if deployment_mode == 'all_mobile':
        mobile_id = 'mobile_0'
        new_scene.deployment_mode = 'all_mobile'
        new_scene.handoff_zones = {}
        new_scene.robots = [
            RobotPlacementIR(
                robot_id=mobile_id,
                embodiment_id=mobile_embodiment,
                role='mobile_generalist',
                spawn_xy=tuple(new_scene.robot_spawn_xy),
                spawn_yaw_rad=math.pi * 0.5,
                assigned_stations=list(new_spec.stations),
                mount_mode='floor',
            )
        ]
        total_steps = 0
        for op in new_spec.operations:
            for sk in op.skills:
                sk.robot_id = mobile_id
                total_steps += 1
        plan = {
            'deployment_mode': 'all_mobile',
            'mobile_embodiment': mobile_embodiment,
            'fixed_stations': [],
            'flexible_stations': list(new_spec.stations),
            'station_owner': {st: mobile_id for st in new_spec.stations},
            'robot_count': 1,
            'fixed_arm_count': 0,
            'handoff_count': 0,
            'fixed_step_count': 0,
            'mobile_step_count': total_steps,
            'fixed_step_ratio': 0.0,
        }
        new_spec.metadata['deployment_plan'] = plan
        return new_spec, new_scene, plan

    if deployment_mode != 'hybrid_workcell':
        raise ValueError(f'Unknown deployment_mode={deployment_mode!r}. Expected "all_mobile" or "hybrid_workcell".')

    # --- HYBRID WORKCELL MODE: Fixed Franka Panda arms on structured stations + Flexible Mobile/Humanoid Courier ---
    fixed_stations = _select_fixed_workcell_stations(new_spec, branch, max_fixed_arms=max_fixed_arms)
    mobile_id = 'mobile_0'
    station_owner: dict[str, str] = {}
    robots: list[RobotPlacementIR] = []
    handoff_zones: dict[str, tuple[float, float, float]] = {}

    for f_idx, st_id in enumerate(fixed_stations):
        fid = f'fixed_{f_idx}'
        station_owner[st_id] = fid
        b = bmap.get(st_id, new_scene.benches[0])
        bx, by, _ = b.position_m
        # Mount Franka Panda cleanly behind bench rear edge (1.07 - 0.085 col_r = 0.985 > 0.95) facing -Y!
        rear_y = by + b.size_m[1] * 0.5 + 0.12
        robots.append(RobotPlacementIR(
            robot_id=fid,
            embodiment_id='fixed_arm',
            role='fixed_workcell',
            spawn_xy=(bx, rear_y),
            spawn_yaw_rad=-math.pi * 0.5,
            assigned_stations=[st_id],
            mount_mode='rear_pedestal',
        ))
        # Front-right Handoff Bay Pad reachable by BOTH rear Franka Panda (dist ~0.85 m) AND front mobile courier (dist ~0.55 m)!
        handoff_zones[st_id] = (bx + 0.24, by - b.size_m[1] * 0.5 + 0.10, bench_top_z)

    flexible_stations = [st for st in new_spec.stations if st not in station_owner]
    for st_id in flexible_stations:
        station_owner[st_id] = mobile_id

    # Flexible mobile/humanoid courier spawns cleanly in the front corridor
    mobile_spawn = tuple(new_scene.robot_spawn_xy)
    robots.append(RobotPlacementIR(
        robot_id=mobile_id,
        embodiment_id=mobile_embodiment,
        role='flexible_courier',
        spawn_xy=mobile_spawn,
        spawn_yaw_rad=math.pi * 0.5,
        assigned_stations=flexible_stations,
        mount_mode='floor',
    ))

    new_scene.deployment_mode = 'hybrid_workcell'
    new_scene.robots = robots
    new_scene.handoff_zones = handoff_zones

    # --- Rewrite branch operations with explicit multi-robot ownership + physical Handoff Bay transfers ---
    obj_station: dict[str, str] = {}
    for sp in new_spec.specimens:
        obj_station[sp.specimen_id] = sp.initial_station_id
    for tl in new_spec.tools:
        obj_station[tl.tool_id] = tl.home_station_id

    obj_holder: dict[str, str | None] = {oid: None for oid in obj_station}
    obj_on_handoff: dict[str, bool] = {oid: False for oid in obj_station}
    mobile_station: str | None = new_spec.stations[0] if new_spec.stations else None
    handoff_count = 0
    fixed_step_count = 0
    mobile_step_count = 0

    def _emit(out: list[SkillStep], skill: str, args: dict[str, Any], rid: str, desc: str = '') -> None:
        nonlocal fixed_step_count, mobile_step_count
        out.append(SkillStep(skill=skill, args=dict(args), description=desc, robot_id=rid))
        if rid == mobile_id:
            mobile_step_count += 1
        else:
            fixed_step_count += 1

    def _ensure_mobile_at(out: list[SkillStep], st_id: str) -> None:
        nonlocal mobile_station
        if mobile_station != st_id:
            _emit(out, 'navigate', {'station_id': st_id}, mobile_id, f'Courier navigate to {st_id}')
            mobile_station = st_id

    def _handoff_transfer(out: list[SkillStep], oid: str, from_rid: str, to_rid: str, at_station: str) -> None:
        """Physically transfer `oid` between two robots via the station's Handoff Bay Pad."""
        nonlocal handoff_count
        if from_rid == to_rid:
            return
        if from_rid == mobile_id:
            _ensure_mobile_at(out, at_station)
        _emit(out, 'place', {'object_id': oid, 'station_id': at_station, 'slot': 'handoff'}, from_rid, f'Handoff drop {oid} at {at_station}')
        obj_holder[oid] = None
        obj_station[oid] = at_station
        obj_on_handoff[oid] = True
        if to_rid == mobile_id:
            _ensure_mobile_at(out, at_station)
        _emit(out, 'pick', {'object_id': oid}, to_rid, f'Handoff pickup {oid} at {at_station}')
        obj_holder[oid] = to_rid
        obj_on_handoff[oid] = False
        handoff_count += 1

    op_map = new_spec.operation_map()
    branch_op_set = set(branch.operation_ids)

    # Process branch operations in execution order so persistent state (obj_station / obj_holder) is exact
    ordered_ops: list[OperationSpec] = [op_map[oid] for oid in branch.operation_ids if oid in op_map]
    # Also route any non-branch operations cleanly with simple station ownership
    extra_ops: list[OperationSpec] = [op for op in new_spec.operations if op.op_id not in branch_op_set]

    for op in ordered_ops:
        routed: list[SkillStep] = []
        orig_skills = list(op.skills)
        for s_idx, sk in enumerate(orig_skills):
            sname = sk.skill
            args = dict(sk.args)

            if sname == 'navigate':
                # Navigation is inserted automatically whenever mobile_0 actually needs to travel
                continue

            if sname in {'open', 'close', 'press_button', 'set_parameter', 'wait_process', 'read_instrument', 'change_tip'}:
                did = args.get('device_id')
                st = new_spec.device_stations.get(did, op.station_id) if did else op.station_id
                owner = station_owner.get(st, mobile_id)
                if owner == mobile_id and sname in {'open', 'close', 'press_button', 'change_tip'}:
                    _ensure_mobile_at(routed, st)
                _emit(routed, sname, args, owner, sk.description)
                continue

            if sname == 'aspirate':
                src_id = args['source_id']
                st = obj_station.get(src_id, op.station_id)
                owner = station_owner.get(st, mobile_id)
                if owner == mobile_id:
                    _ensure_mobile_at(routed, st)
                _emit(routed, sname, args, owner, sk.description)
                continue

            if sname == 'dispense':
                dst_id = args['target_id']
                st = obj_station.get(dst_id, op.station_id)
                owner = station_owner.get(st, mobile_id)
                if owner == mobile_id:
                    _ensure_mobile_at(routed, st)
                _emit(routed, sname, args, owner, sk.description)
                continue

            if sname == 'pick':
                oid = args['object_id']
                cur_st = obj_station.get(oid, op.station_id)
                st_owner = station_owner.get(cur_st, mobile_id)
                dst_st = _next_destination_station(orig_skills, s_idx, oid, new_spec.device_stations, cur_st)

                if obj_holder.get(oid) is not None:
                    # Already held
                    continue

                if st_owner != mobile_id and dst_st != cur_st:
                    # Cross-station pickup from a fixed workcell: fixed arm stages to Handoff Bay, courier picks it up!
                    if not obj_on_handoff.get(oid, False):
                        _emit(routed, 'pick', {'object_id': oid}, st_owner, f'Workcell arm retrieves {oid} for handoff')
                        obj_holder[oid] = st_owner
                        _handoff_transfer(routed, oid, st_owner, mobile_id, cur_st)
                    else:
                        _ensure_mobile_at(routed, cur_st)
                        _emit(routed, 'pick', {'object_id': oid}, mobile_id, f'Courier picks staged {oid}')
                        obj_holder[oid] = mobile_id
                        obj_on_handoff[oid] = False
                elif st_owner == mobile_id:
                    _ensure_mobile_at(routed, cur_st)
                    _emit(routed, 'pick', {'object_id': oid}, mobile_id, sk.description)
                    obj_holder[oid] = mobile_id
                    obj_on_handoff[oid] = False
                else:
                    # Local manipulation inside the fixed workcell
                    _emit(routed, 'pick', {'object_id': oid}, st_owner, sk.description)
                    obj_holder[oid] = st_owner
                    obj_on_handoff[oid] = False
                continue

            if sname == 'mount':
                oid = args['object_id']
                did = args['device_id']
                dev_st = new_spec.device_stations[did]
                dev_owner = station_owner.get(dev_st, mobile_id)
                holder = obj_holder.get(oid)

                if holder is None:
                    # Object wasn't held yet; pick it up first
                    cur_st = obj_station.get(oid, dev_st)
                    if cur_st == dev_st:
                        if dev_owner == mobile_id:
                            _ensure_mobile_at(routed, dev_st)
                        _emit(routed, 'pick', {'object_id': oid}, dev_owner)
                        holder = dev_owner
                        obj_holder[oid] = holder
                    else:
                        src_owner = station_owner.get(cur_st, mobile_id)
                        if src_owner != mobile_id:
                            _emit(routed, 'pick', {'object_id': oid}, src_owner)
                            obj_holder[oid] = src_owner
                            _handoff_transfer(routed, oid, src_owner, mobile_id, cur_st)
                            holder = mobile_id
                        else:
                            _ensure_mobile_at(routed, cur_st)
                            _emit(routed, 'pick', {'object_id': oid}, mobile_id)
                            holder = mobile_id
                            obj_holder[oid] = mobile_id

                if holder != dev_owner:
                    if holder != mobile_id and dev_owner != mobile_id:
                        # Fixed arm A -> mobile courier -> Fixed arm B
                        src_st = obj_station.get(oid, op.station_id)
                        _handoff_transfer(routed, oid, holder, mobile_id, src_st)
                        _handoff_transfer(routed, oid, mobile_id, dev_owner, dev_st)
                    elif holder == mobile_id:
                        # Mobile courier -> Fixed workcell arm
                        _handoff_transfer(routed, oid, mobile_id, dev_owner, dev_st)
                    else:
                        # Fixed arm -> Mobile courier (at fixed arm's station)
                        src_st = obj_station.get(oid, op.station_id)
                        _handoff_transfer(routed, oid, holder, mobile_id, src_st)

                if dev_owner == mobile_id:
                    _ensure_mobile_at(routed, dev_st)
                _emit(routed, 'mount', {'object_id': oid, 'device_id': did}, dev_owner, sk.description)
                obj_holder[oid] = None
                obj_station[oid] = dev_st
                obj_on_handoff[oid] = False
                continue

            if sname == 'unmount':
                oid = args['object_id']
                did = args['device_id']
                dev_st = new_spec.device_stations[did]
                dev_owner = station_owner.get(dev_st, mobile_id)
                if dev_owner == mobile_id:
                    _ensure_mobile_at(routed, dev_st)
                _emit(routed, 'unmount', {'object_id': oid, 'device_id': did}, dev_owner, sk.description)
                obj_holder[oid] = dev_owner
                obj_station[oid] = dev_st
                obj_on_handoff[oid] = False
                continue

            if sname == 'place':
                oid = args['object_id']
                dst_st = args.get('station_id', op.station_id)
                dst_owner = station_owner.get(dst_st, mobile_id)
                holder = obj_holder.get(oid)
                if holder is None:
                    continue

                if holder == dst_owner:
                    if holder == mobile_id:
                        _ensure_mobile_at(routed, dst_st)
                    _emit(routed, 'place', {'object_id': oid, 'station_id': dst_st}, holder, sk.description)
                    obj_holder[oid] = None
                    obj_station[oid] = dst_st
                    obj_on_handoff[oid] = False
                elif holder != mobile_id and dst_owner != mobile_id:
                    # Fixed arm A holding -> handoff to mobile courier -> handoff to Fixed arm B -> stow
                    src_st = obj_station.get(oid, op.station_id)
                    _handoff_transfer(routed, oid, holder, mobile_id, src_st)
                    _handoff_transfer(routed, oid, mobile_id, dst_owner, dst_st)
                    _emit(routed, 'place', {'object_id': oid, 'station_id': dst_st}, dst_owner, f'Stow {oid} on {dst_st}')
                    obj_holder[oid] = None
                    obj_station[oid] = dst_st
                    obj_on_handoff[oid] = False
                elif holder != mobile_id and dst_owner == mobile_id:
                    # Fixed arm holding -> handoff to courier -> courier delivers to flexible station
                    src_st = obj_station.get(oid, op.station_id)
                    _handoff_transfer(routed, oid, holder, mobile_id, src_st)
                    _ensure_mobile_at(routed, dst_st)
                    _emit(routed, 'place', {'object_id': oid, 'station_id': dst_st}, mobile_id, sk.description)
                    obj_holder[oid] = None
                    obj_station[oid] = dst_st
                    obj_on_handoff[oid] = False
                else:
                    # Mobile courier holding -> deliver onto fixed workcell's Handoff Bay, fixed arm stows cleanly!
                    _handoff_transfer(routed, oid, mobile_id, dst_owner, dst_st)
                    _emit(routed, 'place', {'object_id': oid, 'station_id': dst_st}, dst_owner, f'Stow {oid} on {dst_st}')
                    obj_holder[oid] = None
                    obj_station[oid] = dst_st
                    obj_on_handoff[oid] = False
                continue

            # Fallback for any custom skill
            owner = station_owner.get(op.station_id, mobile_id)
            _emit(routed, sname, args, owner, sk.description)

        op.skills = routed

    for op in extra_ops:
        owner = station_owner.get(op.station_id, mobile_id)
        for sk in op.skills:
            sk.robot_id = owner

    # Expand max_steps slightly if handoffs added steps on very long protocols
    total_routed_steps = fixed_step_count + mobile_step_count
    if total_routed_steps + len(ordered_ops) + 40 > new_spec.contract.max_steps:
        new_spec.contract.max_steps = total_routed_steps + len(ordered_ops) + 80

    plan = {
        'deployment_mode': 'hybrid_workcell',
        'mobile_embodiment': mobile_embodiment,
        'fixed_stations': list(fixed_stations),
        'flexible_stations': list(flexible_stations),
        'station_owner': dict(station_owner),
        'robot_count': len(robots),
        'fixed_arm_count': len(fixed_stations),
        'handoff_count': handoff_count,
        'fixed_step_count': fixed_step_count,
        'mobile_step_count': mobile_step_count,
        'fixed_step_ratio': round(fixed_step_count / max(1, total_routed_steps), 4),
    }
    new_spec.metadata['deployment_plan'] = plan
    return new_spec, new_scene, plan
