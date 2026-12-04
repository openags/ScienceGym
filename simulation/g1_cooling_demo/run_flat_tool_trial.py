"""Attempt fresh visual acquisition and actuation of the flat 2A tool.

Reuses the explicit old controller settings except the declared new geometry,
appearance, finger preshape, force targets and integration period. The 2A
small-deflection estimate proposes targets; only actual native interaction can
validate them. Neither the old tool success nor static fits transfer success.
"""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha
from run_tool_grasp import run

SOURCE_BYTES=Path(__file__).read_bytes()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ['station', 'reference_run', 'output']:
        p.add_argument(n, type=Path)
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--release-preserve-posture',action='store_true',
                   help='Keep acquired non-closing finger references while opening the drivers')
    p.add_argument('--release-driver-openings',nargs=3,type=float,
                   help='Thumb, index, middle extra release opening, each within the original 0 to 0.08 rad bound')
    a = p.parse_args()
    station, reference, output = [getattr(a, n).resolve() for n in ['station', 'reference_run', 'output']]
    c = json.loads((reference/'contract.json').read_text())
    result = json.loads((reference/'result.json').read_text())
    assert sha(reference/'contract.json') == result['contract_sha256'] and result['failure'] is None
    prior = json.loads((reference/'policy_source/tool_prior.json').read_text())
    assert sha(reference/'policy_source/tool_prior.json') == c['controller_prior_sha256']
    assert c['actor_module'] == 'visual_tool_actor' and c['hand_kind'] == 'unitree_three_finger'
    for name in ['physical_review.json', 'controller_replay.json', 'source_limit_review.json']:
        report = json.loads((reference/name).read_text())
        assert report['passed'], name
    assert sha(station/'robot_predictor.xml') == sha(reference/'controller_model/world.xml')
    # Future additions must be mapped deliberately, rather than silently lost.
    expected = {'initial_robot_qpos','close_timeout_s','scope','vision_and_approach_qualified',
        'robot_contact_features','closing_drivers','closing_signs','hold_force_proxy_n',
        'lift_force_proxy_threshold_n','release_extra_opening_rad','tool_lift_height_m',
        'lower_xy_offset_m','tool_force_ramp_s','tool_cartesian_fingers',
        'tool_squeeze_force_proxy_n','tool_force_relative_band','tool_cartesian_normal_gain_m_per_n_s',
        'grasp_proximal_preshape_rad','grasp_driver_command_excursion_rad','resolve_tool_pose_ambiguity',
        'post_release_withdrawal_m','grasp_geometry','tool_shape_sha256','appearance_threshold_uint8',
        'approach_velocity_feedforward'}
    assert set(prior) == expected, (set(prior)-expected, expected-set(prior))
    solver = c['contact_solver_revision']['selected_option_attributes']
    kwargs = dict(duration=c['duration_limit_s'], close_timeout=prior['close_timeout_s'],
        thumb_force=prior['hold_force_proxy_n'][0], lift_force=prior['lift_force_proxy_threshold_n'][0],
        approach_feedforward=prior['approach_velocity_feedforward'],
        resolve_tool_pose_ambiguity=prior['resolve_tool_pose_ambiguity'],
        release_extra_opening=prior['release_extra_opening_rad'],
        tool_lift_height=prior['tool_lift_height_m'], lower_xy_offset=prior['lower_xy_offset_m'],
        tool_force_ramp=prior['tool_force_ramp_s'], tool_cartesian_fingers=prior['tool_cartesian_fingers'],
        tool_squeeze_force=prior['tool_squeeze_force_proxy_n'][0],
        tool_force_band=prior['tool_force_relative_band'],
        tool_normal_gain=prior['tool_cartesian_normal_gain_m_per_n_s'],
        tool_index_fraction=c['tool_actuation_contract']['coordinated_fingers']['opposing_index_load_fraction'],
        grasp_proximal_preshape=prior['grasp_proximal_preshape_rad'],
        grasp_driver_excursion=prior['grasp_driver_command_excursion_rad'],
        hand_contact_impedance=c['hand_tool_compliance_revision']['selected_impedance'],
        contact_cone=solver['cone'], contact_impratio=float(solver['impratio']),
        physics_timestep=float(solver['timestep']), physics_threads=c['physics_worker_threads'],
        sleep_idle_keys=c['native_idle_key_sleep_revision'] is not None)
    scene=json.loads((station/'contract.json').read_text())
    assert scene['flat_tool_revision']['product']=='Ideal-tek 2A.SA.0'
    assert scene['flat_tool_revision']['qualification_transferred'] is False
    # The 2A profile predicts about 3.66 mm/N tip-gap reduction at this grasp.
    # Keep an open gap at holding force; close near 0.2 mm in a free-tool stroke.
    kwargs.update(thumb_force=.9,lift_force=.75,tool_squeeze_force=1.85,
                  physics_timestep=.0002,sleep_idle_references=True,prepare_only=a.prepare_only)
    if a.release_preserve_posture:kwargs['release_preserve_posture']=True
    if a.release_driver_openings is not None:kwargs['release_driver_openings']=a.release_driver_openings
    result = run(station, output, **kwargs)
    actual = json.loads((output/'policy_source/tool_prior.json').read_text())
    allowed={'initial_robot_qpos','robot_contact_features','grasp_geometry','tool_shape_sha256',
             'appearance_threshold_uint8','hold_force_proxy_n','lift_force_proxy_threshold_n',
             'tool_squeeze_force_proxy_n'}
    copied = {k: actual[k] == prior[k] for k in prior if k not in allowed}
    added={'appearance_comparison'}
    if a.release_preserve_posture:
        added.add('release_preserve_posture')
        assert actual['release_preserve_posture'] is True
    if a.release_driver_openings is not None:
        added.add('release_driver_openings_rad')
        assert actual['release_driver_openings_rad']==a.release_driver_openings
    assert set(actual)-set(prior)==added
    changes={k:dict(previous=prior[k],selected=actual[k]) for k in allowed}
    assert actual['appearance_comparison']=='above'
    assert all(copied.values()),'Unintended control-profile change'

    (output/'source_snapshot'/Path(__file__).name).write_bytes(SOURCE_BYTES)
    receipt = dict(scope=__doc__, reference_contract_sha256=sha(reference/'contract.json'),
        source_profile_sha256=c['controller_prior_sha256'], selected_arguments=kwargs,
        unchanged_controller_settings=copied, declared_profile_changes=changes,
        added_appearance_comparison=actual['appearance_comparison'], passed_declared_profile=all(copied.values()),
        added_controller_settings={k:actual[k] for k in sorted(added)},
        launcher_sha256=sha(output/'source_snapshot'/Path(__file__).name),
        reference_success_transferred=False,
        **({'preparation_sha256':sha(output/'preparation.json')} if a.prepare_only else {'result_sha256':sha(output/'result.json')}))
    (output/'profile_reuse.json').write_text(json.dumps(receipt, indent=2)+'\n')
    raise SystemExit(0 if (a.prepare_only or result['failure'] is None) and receipt['passed_declared_profile'] else 1)


if __name__ == '__main__':
    main()
