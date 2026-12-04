"""Check button-well clearance and native contacts after panel simplification.

These geometry and recorded-state checks do not replace a fresh controller run.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from device_contact_scope import device_geom_ids, sha
from check_device_contact_scope import external_contacts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('press_run', type=Path); p.add_argument('scope_revision', type=Path)
    p.add_argument('candidate', type=Path); p.add_argument('output', type=Path)
    a = p.parse_args()
    run, scope, candidate, out = [v.resolve() for v in [a.press_run, a.scope_revision, a.candidate, a.output]]
    revision = json.loads((candidate/'revision.json').read_text())
    scope_report = json.loads((scope/'revision.json').read_text())
    assert sha(run/'world.xml') == scope_report['input_world_sha256']
    assert sha(scope/'world.xml') == scope_report['world_sha256'] == revision['input_world_sha256']
    assert sha(candidate/'world.xml') == revision['world_sha256']
    result = json.loads((run/'result.json').read_text())
    assert sha(run/'trace.npz') == result['trace_sha256']
    original, changed = [mujoco.MjModel.from_xml_path(str(f/'world.xml')) for f in [run, candidate]]
    proxies = [changed.geom(name).id for name in revision['proxy_geom_names']]
    axes = np.array(revision['instrument_frame_axes'])
    lo, hi = np.array(revision['panel_bounds_in_frame_m'])
    floor = revision['well_floor_in_frame_m']
    centers = np.array(revision['well_centers_in_frame_m'])
    radius = revision['well_radius_m']
    radial_error = revision['maximum_well_radial_clearance_increase_m']
    halfspaces = []
    for gid in proxies:
        mid = int(changed.geom_dataid[gid]); start, count = changed.mesh_vertadr[mid], changed.mesh_vertnum[mid]
        v = changed.mesh_vert[start:start+count].astype(float)
        v = v @ Rotation.from_quat(changed.geom_quat[gid], scalar_first=True).as_matrix().T + changed.geom_pos[gid]
        halfspaces.append(ConvexHull(v @ axes).equations)
    def occupied(points):
        return np.logical_or.reduce([np.all(points @ eq[:, :3].T + eq[:, 3] <= 1e-8, axis=1) for eq in halfspaces])
    well_points = np.vstack([np.column_stack((c + np.column_stack((np.cos(np.arange(16)*np.pi/8),
        np.sin(np.arange(16)*np.pi/8)))*r, np.full(16, (floor+hi[2])/2)))
        for c in centers for r in [0., radius-.0001]])
    bottom_points = np.column_stack((centers, np.full(4, floor-.0001)))
    grid = np.array([[x, y, (floor+hi[2])/2] for x in np.linspace(lo[0]+.002, hi[0]-.002, 61)
                     for y in np.linspace(lo[1]+.002, hi[1]-.002, 31)])
    away = np.min(np.linalg.norm(grid[:, None, :2]-centers[None], axis=2), axis=1) > radius+radial_error+.00002
    checks = dict(wells_remain_open=not bool(occupied(well_points).any()),
        well_floors_remain_solid=bool(occupied(bottom_points).all()),
        surrounding_panel_remains_obstacle=bool(occupied(grid[away]).all()),
        source_visual_and_non_panel_geometry_preserved=revision['non_panel_geometry_and_all_visuals_preserved'])
    data = mujoco.MjData(changed)
    travel_checks = []
    imported = json.loads((run/'laboratory_import.json').read_text())
    for key in range(4):
        name = next(r['geom'] for r in imported['parts'] if r['instance']=='nicolet' and r['source_part']=='scan_key_'+str(key))
        key_geom = changed.geom(name).id
        for travel in [0., .00015, .0003]:
            mujoco.mj_resetData(changed, data)
            data.joint('nicolet_key_slide_'+str(key)).qpos[0] = travel
            mujoco.mj_forward(changed, data)
            distances = [mujoco.mj_geomDistance(changed, data, key_geom, gid, .02, None) for gid in proxies]
            travel_checks.append(dict(key=key, travel_m=travel, minimum_panel_distance_m=float(min(distances))))
    checks['four_keys_clear_panel_through_travel'] = all(r['minimum_panel_distance_m'] >= -1e-6 for r in travel_checks)
    contact_rows = []
    ids = [device_geom_ids(m) for m in [original, changed]]
    datas = [mujoco.MjData(m) for m in [original, changed]]
    target_seen = False
    with np.load(run/'trace.npz') as trace:
        times, qpos, qvel = trace['time'], trace['qpos'], trace['qvel']
        key_index = original.joint('nicolet_key_slide_1').qposadr[0]
        indices = sorted(set([int(np.argmin(abs(times-t))) for t in np.arange(0, times[-1], .25)] +
                             [int(np.argmax(qpos[:, key_index])), len(times)-1]))
        for index in indices:
            contacts = []
            for model, data, device in zip([original, changed], datas, ids):
                data.qpos[:] = qpos[index]; data.qvel[:] = qvel[index]
                mujoco.mj_forward(model, data)
                contacts.append(external_contacts(model, data, device))
                if model is changed:
                    for c in data.contact:
                        bodies = {model.body(int(model.geom_bodyid[int(g)])).name for g in c.geom}
                        target_seen |= {'nicolet_key_1', 'right_hand_index_1_link'} <= bodies
            same = len(contacts[0]) == len(contacts[1]) and all(x[:2]==y[:2] and
                np.allclose(x[2:], y[2:], atol=1e-10, rtol=0) for x,y in zip(*contacts))
            contact_rows.append(dict(time_s=float(times[index]), external_contacts_preserved=bool(same),
                                     counts=[len(c) for c in contacts]))
    checks['recorded_external_contacts_preserved'] = all(r['external_contacts_preserved'] for r in contact_rows)
    checks['finger_key_contact_retained'] = bool(target_seen)
    report = dict(scope=__doc__, candidate_revision_sha256=sha(candidate/'revision.json'),
        source_trace_sha256=result['trace_sha256'], checks=checks, passed=all(checks.values()),
        grid_points_checked=int(away.sum()), well_points_checked=len(well_points),
        key_travel_checks=travel_checks, sampled_press_states=contact_rows,
        fresh_execution=False, qualified_robot_skill=False, qualified_paper_branch=False,
        other_equipment_proxies_and_complete_episode_pending=True)
    out.mkdir(parents=True, exist_ok=False)
    for name in [Path(__file__).name, 'device_contact_scope.py', 'check_device_contact_scope.py']:
        shutil.copyfile(Path(__file__).with_name(name), out/name)
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'], checks=checks, sampled_press_states=len(contact_rows),
        proxy_cells=len(proxies), minimum_button_clearance_m=min(r['minimum_panel_distance_m'] for r in travel_checks)), indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
