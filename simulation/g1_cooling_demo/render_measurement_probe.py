"""Render independently replayed full-room diagnostic states without overlays.

Rendering copies only recorded states into a separate render-only data object.
It never synthesizes physical transitions or upgrades a diagnostic to a demo.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent
SOURCE_BYTES = Path(__file__).read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['run', 'replay', 'output']:
        parser.add_argument(name, type=Path)
    parser.add_argument('--subject', choices=['cover', 'specimen', 'retained_specimen', 'reference', 'cover_reference', 'station_step', 'payload', 'inspection', 'station_entry', 'vacuum_pen', 'vacuum_pen_button', 'vacuum_pen_suction'], required=True)
    parser.add_argument('--preview', action='store_true')
    parser.add_argument('--azimuth', type=float, default=210.)
    parser.add_argument('--contact-azimuth',type=float)
    parser.add_argument('--contact-elevation',type=float,default=-25.)
    parser.add_argument('--overview-distance',type=float,default=3.2)
    args = parser.parse_args()
    if not 2.3<=args.overview_distance<=6.:parser.error('Overview distance must retain a full-body laboratory view')
    run, replay, out = [getattr(args, n).resolve() for n in ['run', 'replay', 'output']]
    original = json.loads((run/'review.json').read_text())
    independent_path=replay/('physical_review.json' if args.subject in {'inspection','station_entry'} else 'review.json')
    independent = json.loads(independent_path.read_text())
    contract = original if args.subject.startswith('vacuum_pen') else json.loads((run/'contract.json').read_text())
    assert independent.get('source_trace_sha256',independent.get('trace_sha256')) == original['trace_sha256'] == sha(run/'trace.npz')
    if args.subject in {'inspection','station_entry'}:
        assert independent['source_contract_sha256']==sha(run/'contract.json')
        assert contract['world_sha256']==sha(run/'world.xml')
        assert original['passed_runtime_diagnostic'] and not contract.get('sample_request')
    else:
        assert independent.get('source_world_sha256',independent.get('world_sha256')) == contract['world_sha256'] == sha(run/'world.xml')
        assert independent['source_review_sha256'] == sha(run/'review.json')
    controller_review_path=None
    if args.subject=='station_entry':
        controller_review_path=run/'controller_replay.json'
        controller_review=json.loads(controller_review_path.read_text())
        assert controller_review['passed'] and all(controller_review['checks'].values())
        assert controller_review['source_contract_sha256']==sha(run/'contract.json')
        assert controller_review['source_trace_sha256']==original['trace_sha256']
        assert controller_review['source_review_sha256']==sha(run/'review.json')
        assert independent['source_review_sha256']==sha(run/'review.json')
    pass_key = 'passed_independent_opening_probe' if args.subject == 'cover' else 'passed_independent_full_body_probe'
    if args.subject=='cover' and contract.get('motion')=='closing':
        pass_key='passed_independent_closing_probe'
    if args.subject=='cover' and contract.get('motion')=='opening_bridge_closing':
        pass_key='passed_independent_open_close_probe'
    if args.subject=='reference':pass_key='passed_independent_reference_probe'
    if args.subject=='cover_reference':pass_key='passed_independent_cover_reference'
    if args.subject=='station_step':pass_key='passed_independent_station_step'
    if args.subject=='payload':pass_key='passed_independent_payload'
    if args.subject in {'inspection','station_entry'}:pass_key='passed'
    if args.subject=='retained_specimen':pass_key='passed_independent_retained_specimen'
    if args.subject=='vacuum_pen_button':pass_key='passed_independent_button'
    if args.subject=='vacuum_pen_suction':pass_key='passed_independent_suction_cycle'
    assert independent[pass_key]
    load(contract.get('collision_plugins',[]), sha(HERE/'frozen_collision_plugins.py'))
    model = mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    data = mujoco.MjData(model)
    with np.load(run/'trace.npz') as trace:
        samples = trace['samples']
    data.qpos[:] = samples[0, 1:1+model.nq]
    mujoco.mj_forward(model, data)
    robot = data.body('pelvis').xpos.copy()
    focus = (data.body('optical_witness_white').xpos.copy() if args.subject in {'specimen','retained_specimen'}
             else np.array([6.18, -5.489, 1.18]))
    if args.subject=='reference':focus=data.body('pike_reference').xpos.copy()
    if args.subject in {'payload','inspection','station_entry'}:focus=data.body('tweezer').xpos.copy()
    if args.subject.startswith('vacuum_pen'):focus=data.body('vacuum_pen').xpos.copy()+np.array([0.,0.,.08])
    sequence=args.subject=='cover_reference'
    background_sequence=sequence and bool(contract.get('background_continuation'))
    station_begin=key_begin=None
    return_begin=next((p['begin_s'] for p in contract.get('phases',[]) if p['name']=='return_walk'),None)
    reopen_begin=next((p['begin_s'] for p in contract.get('phases',[]) if p['name']=='reopen_handoff'),None)
    retrieve_begin=next((p['begin_s'] for p in contract.get('phases',[]) if p['name']=='retrieve_reference'),None)
    if background_sequence:
        assert original['station_controller_record_sha256']==sha(run/'station_controller_record.json')
        station_record=json.loads((run/'station_controller_record.json').read_text())
        station_begin=next(p['begin_s'] for p in contract['phases'] if p['name']=='station_keys')
        key_begin=station_begin+station_record['key_time_origin_s']
    if sequence:focus=np.array([6.18,-5.2,1.1])
    if args.subject=='station_step':focus=robot+np.array([0.,0.,-.35])
    overview_focus=(robot+focus)/2;overview_focus[2]=.8
    views = dict(overview=dict(lookat=overview_focus.tolist(), distance=args.overview_distance,
                              azimuth=args.azimuth, elevation=-18.),
                 contact=dict(lookat=focus.tolist(), distance=1.25 if args.subject=='station_step' else .9 if args.subject == 'cover' or sequence else .16 if args.subject=='retained_specimen' else .45,
                              azimuth=args.azimuth if args.contact_azimuth is None else args.contact_azimuth,
                              elevation=args.contact_elevation))
    model.mat_rgba[:, :3] = np.clip(model.mat_rgba[:, :3], 0, 1)**(1/2.2)
    for i in range(model.ntex):
        if not model.texture(i).name.startswith('lab_texture_'):
            continue
        start, h, w, c = model.tex_adr[i], model.tex_height[i], model.tex_width[i], model.tex_nchannel[i]
        pixels = model.tex_data[start:start+h*w*c].reshape(h, w, c)
        pixels[:] = pixels[::-1].copy()
    model.vis.headlight.ambient[:] = .5
    model.vis.headlight.diffuse[:] = .5
    renderer = mujoco.Renderer(model, height=720, width=1280, max_geom=model.ngeom+1000)
    option = mujoco.MjvOption()
    option.geomgroup[3] = 0
    option.sitegroup[:] = 0
    out.mkdir(parents=True, exist_ok=False)
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    fps, duration = 24, float(samples[-1, 0])
    count = math.ceil(duration*fps)
    outputs, frame_indices = {}, {}
    try:
        for name, config in views.items():
            camera = mujoco.MjvCamera()
            for key, value in config.items():
                if key == 'lookat':
                    camera.lookat[:] = value
                else:
                    setattr(camera, key, value)
            poster_frames=[0,round(count*.5),round(count*.7),count-1]
            selected = poster_frames if args.preview else range(count)
            encoder = None
            if not args.preview:
                encoder = subprocess.Popen(['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                    '-s', '1280x720', '-r', str(fps), '-i', '-', '-an', '-c:v', 'libx264', '-preset', 'fast',
                    '-crf', '21', '-threads', '4', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                    str(out/(name+'.rendering.mp4'))], stdin=subprocess.PIPE)
            indices = []
            try:
                for frame in selected:
                    requested = duration if frame == count-1 else frame/fps
                    index = min(int(np.searchsorted(samples[:, 0], requested)), len(samples)-1)
                    indices.append(index)
                    row = samples[index]
                    data.time, data.qpos[:], data.qvel[:] = row[0], row[1:1+model.nq], row[1+model.nq:]
                    if model.nflex or model.ntendon:
                        mujoco.mj_forward(model,data)
                    else:
                        # Rendering rigid recorded geometry needs transforms,
                        # cameras and lights, not another constraint solve.
                        # Pixel/transform equivalence was checked on the
                        # independently verified background recording.
                        mujoco.mj_kinematics(model,data);mujoco.mj_camlight(model,data)
                    if name=='contact' and args.subject in {'reference','cover_reference'}:
                        # Camera motion alone follows recorded object coordinates.
                        # The physical state is always one original trace sample.
                        object_focus=data.body('pike_reference').xpos.copy()
                        if sequence:
                            begin=contract['phases'][2]['begin_s']
                            weight=float(np.clip((data.time-begin+3.)/3.,0.,1.))
                            weight=weight*weight*(3.-2.*weight)
                            camera.lookat[:]=(1.-weight)*focus+weight*object_focus
                            if contract.get('reference_cycle')=='install_then_close':
                                closing_begin=contract['phases'][3]['begin_s']
                                closing_weight=float(np.clip((data.time-closing_begin)/3.,0.,1.))
                                closing_weight=closing_weight*closing_weight*(3.-2.*closing_weight)
                                camera.lookat[:]=(1.-closing_weight)*camera.lookat+closing_weight*focus
                            if background_sequence:
                                walk_weight=float(np.clip((data.time-station_begin+2.)/2.,0.,1.))
                                walk_weight=walk_weight*walk_weight*(3.-2.*walk_weight)
                                soles=np.mean([data.site(side+'_sole').xpos for side in ['left','right']],axis=0)
                                camera.lookat[:]=(1.-walk_weight)*camera.lookat+walk_weight*(soles+np.array([0.,0.,.15]))
                                camera.distance=(1.-walk_weight)*config['distance']+walk_weight*1.25
                                camera.elevation=(1.-walk_weight)*config['elevation']-walk_weight*12.
                                key_weight=float(np.clip((data.time-key_begin+1.)/2.,0.,1.))
                                key_weight=key_weight*key_weight*(3.-2.*key_weight)
                                row_focus=np.mean([data.body('nicolet_key_'+str(i)).xpos for i in [1,2]],axis=0)
                                camera.lookat[:]=(1.-key_weight)*camera.lookat+key_weight*(row_focus+np.array([0.,0.,.025]))
                                camera.distance=(1.-key_weight)*camera.distance+key_weight*.7
                                camera.elevation=(1.-key_weight)*camera.elevation+key_weight*config['elevation']
                                if return_begin is not None:
                                    return_weight=float(np.clip((data.time-return_begin)/2.,0.,1.))
                                    return_weight=return_weight*return_weight*(3.-2.*return_weight)
                                    camera.lookat[:]=(1.-return_weight)*camera.lookat+return_weight*(soles+np.array([0.,0.,.15]))
                                    camera.distance=(1.-return_weight)*camera.distance+return_weight*1.25
                                    camera.elevation=(1.-return_weight)*camera.elevation-return_weight*12.
                                if reopen_begin is not None:
                                    recovery_weight=float(np.clip((data.time-reopen_begin)/2.,0.,1.))
                                    recovery_weight=recovery_weight*recovery_weight*(3.-2.*recovery_weight)
                                    recovery_focus=focus.copy()
                                    if retrieve_begin is not None:
                                        retrieval_weight=float(np.clip((data.time-retrieve_begin+2.)/2.,0.,1.))
                                        retrieval_weight=retrieval_weight*retrieval_weight*(3.-2.*retrieval_weight)
                                        recovery_focus=(1.-retrieval_weight)*recovery_focus+retrieval_weight*object_focus
                                    camera.lookat[:]=(1.-recovery_weight)*camera.lookat+recovery_weight*recovery_focus
                                    camera.distance=(1.-recovery_weight)*camera.distance+recovery_weight*config['distance']
                                    camera.elevation=(1.-recovery_weight)*camera.elevation+recovery_weight*config['elevation']
                        else:camera.lookat[:]=object_focus
                    if args.subject in {'payload','inspection','station_entry'}:
                        object_focus=data.body('tweezer').xpos.copy()
                        camera.lookat[:]=object_focus if name=='contact' else (data.body('pelvis').xpos+object_focus)/2.
                    if name=='overview':camera.lookat[2]=.8
                    renderer.update_scene(data, camera=camera, scene_option=option)
                    pixels = renderer.render().copy()
                    if encoder:
                        encoder.stdin.write(pixels.tobytes())
                    if frame in poster_frames:
                        path = out/(name+f'_{frame:04d}.png')
                        Image.fromarray(pixels).save(path)
                        outputs[path.name] = sha(path)
                    if frame % 120 == 0:
                        print(json.dumps(dict(view=name, frame=frame, total=count)), flush=True)
                if encoder:
                    encoder.stdin.close()
                    if encoder.wait() != 0:
                        raise RuntimeError('Video encoding failed')
                    (out/(name+'.rendering.mp4')).rename(out/(name+'.mp4'))
                    outputs[name+'.mp4'] = sha(out/(name+'.mp4'))
            finally:
                if encoder and encoder.poll() is None:
                    encoder.kill()
                    encoder.wait()
            frame_indices[name] = indices
    finally:
        renderer.close()
    receipt = dict(scope=__doc__, subject=args.subject, preview_only=args.preview,
        source_review_sha256=sha(run/'review.json'), independent_review_sha256=sha(independent_path),
        controller_review_sha256=None if controller_review_path is None else sha(controller_review_path),
        trace_sha256=sha(run/'trace.npz'), world_sha256=sha(run/'world.xml'),
        renderer_sha256=sha(out/Path(__file__).name), outputs=outputs,
        camera_views=views, frame_to_trace_index=frame_indices, fps=fps,
        reference_tracking_camera=args.subject in {'reference','cover_reference'},
        walking_and_key_camera_tracking=background_sequence,
        recorded_duration_s=duration, video_duration_s=None if args.preview else count/fps,
        physics_interpolation=False, overlays=False, original_complete_room=True,
        presentation_adjustments=['Display gamma', 'GLTF texture origin correction', 'Headlight brightness'],
        render_state_update='forward' if model.nflex or model.ntendon else 'rigid_kinematics_and_camlight',
        qualified_complete_experiment=False)
    (out/'render_receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(dict(outputs=list(outputs))), flush=True)


if __name__ == '__main__':
    main()
