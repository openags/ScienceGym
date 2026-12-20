"""Open a built instrument in MuJoCo, or export its MJCF with external mesh paths."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build_scene(device_type: str, with_g1: bool) -> str:
    from sciencegym.assets.articulated_contract import load_articulated_instrument, operation_mjcf

    art = load_articulated_instrument(device_type)
    width, depth, height = size = tuple(art['real_dimensions_m'])
    # Allow room for removable carriers in front of the enclosure. Phenom's
    # carrier starts at y=-405 mm and the pull tab extends to -475 mm.
    front = max(.53, depth / 2 + .15)
    rear = depth / 2 + .1
    bench_width = max(.8, width + .3)
    bench_y = (rear - front) / 2
    floor_mounted = art.get('support_surface') == 'floor'
    top = 0. if floor_mounted else (.78 if with_g1 else .06)
    pos = (0., 0., top - art.get('bottom_z_local_m', -height / 2))
    if with_g1:
        from sciencegym.backends.mujoco_backend import compile_scene_to_mjcf
        from sciencegym.embodiments.catalog import create_embodiment
        from sciencegym.embodiments.real_robots import find_menagerie_root
        from sciencegym.schema.lab_scene import BenchIR, DeviceIR, LabSceneIR

        if find_menagerie_root() is None:
            raise SystemExit('Set SCIENCEGYM_ROBOT_ASSETS to the local MuJoCo Menagerie directory.')
        benches = [] if floor_mounted else [
            BenchIR('bench', (0., bench_y, top / 2), (bench_width, front + rear, top))]
        device = DeviceIR('instrument', device_type, 'floor' if floor_mounted else 'bench',
                          pos, size, (.8, .8, .8, 1.),
                          has_lid=bool(art['operation_model'].get('lid_joint')),
                          port_local_offset_m=art.get('sample_port_local_m'), real_dimensions_m=size)
        scene = LabSceneIR('instrument_view', benches=benches, devices=[device],
                           robot_spawn_xy=(0., -front - .46))
        xml, meta = compile_scene_to_mjcf(scene, create_embodiment('legged_humanoid'))
        if meta['robots'][meta['primary_robot_id']].get('cad_model') != 'unitree_g1_29dof_dex3':
            raise SystemExit('The configured robot pack did not provide G1 29DoF with dual Dex3.')
        model = ET.fromstring(xml)
        focus = (0., -front / 2, max(.78, height / 2) if floor_mounted else top)
        extent = 1.15 * max(2.1, width, height + top)
    else:
        model, _ = operation_mjcf(art, 'instrument', pos)
        world = model.find('worldbody')
        if floor_mounted:
            ET.SubElement(world, 'geom', type='plane', name='floor', contype='4', conaffinity='7',
                          size='3 3 .02', rgba='.75 .78 .81 1')
        else:
            ET.SubElement(world, 'geom', type='box', name='bench', contype='4', conaffinity='7',
                          pos=f'0 {bench_y} {top / 2}', rgba='.75 .78 .81 1',
                          size=f'{bench_width / 2} {(front + rear) / 2} {top / 2}')
        ET.SubElement(world, 'light', pos='0 -1 2', dir='0 .5 -1')
        ET.SubElement(model.find('asset'), 'texture', type='skybox', builtin='gradient',
                      rgb1='.94 .95 .97', rgb2='.94 .95 .97', width='256', height='1536')

    visual = model.find('visual')
    if visual is None:
        visual = ET.SubElement(model, 'visual')
    camera = visual.find('global')
    if camera is None:
        camera = ET.SubElement(visual, 'global')
    camera.set('azimuth', '126' if with_g1 else '110')
    camera.set('elevation', '-22')
    if with_g1:
        ET.SubElement(model, 'statistic', center=' '.join(map(str, focus)), extent=str(extent))
    ET.indent(model)
    return ET.tostring(model, encoding='unicode')


def finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("expected a finite number")
    return number


def set_pose(model, data, assignments: list[str]) -> None:
    import mujoco

    seen = set()
    for assignment in assignments:
        key, _, text = assignment.partition('=')
        name = 'instrument__' + key.removeprefix('instrument__')
        try:
            value = finite(text)
        except ValueError:
            raise ValueError(f'Expected --joint NAME=VALUE with a finite value, got {assignment!r}') from None
        if name in seen:
            raise ValueError(f'Duplicate setting for {name}')
        seen.add(name)
        joint_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        if joint_id < 0:
            available = [model.joint(i).name.removeprefix('instrument__') for i in range(model.njnt)
                         if model.joint(i).name.startswith('instrument__')]
            raise ValueError(f'Unknown instrument joint {key!r}. Available: {", ".join(available)}')
        if model.jnt_type[joint_id] not in (mujoco.mjtJoint.mjJNT_HINGE, mujoco.mjtJoint.mjJNT_SLIDE):
            raise ValueError(f'{name} is not a hinge or slide joint')
        lo, hi = model.jnt_range[joint_id]
        if model.jnt_limited[joint_id] and not lo <= value <= hi:
            raise ValueError(f'{name} must be in [{lo}, {hi}]')
        data.qpos[model.jnt_qposadr[joint_id]] = value


def set_camera(camera, args) -> None:
    if args.lookat is not None:
        camera.lookat[:] = args.lookat
    for key in ('distance', 'azimuth', 'elevation'):
        value = getattr(args, key)
        if value is not None:
            setattr(camera, key, value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('device_type', nargs='?', help='Instrument type from --list')
    parser.add_argument('--list', action='store_true', help='List built operation models')
    parser.add_argument('--build-root', type=Path, default=Path(os.environ.get(
        'SCIENCEGYM_ASSET_BUILD_ROOT', ROOT.parent / 'ScienceGym_hub/asset_builds')))
    parser.add_argument('--with-g1', action='store_true', help='Include the local G1 with dual Dex3')
    parser.add_argument('--joint', metavar='NAME=VALUE', action='append', default=[],
                        help='Set an instrument hinge (rad) or slide (m). Repeat for multiple joints.')
    parser.add_argument('--lookat', type=finite, nargs=3, metavar=('X', 'Y', 'Z'), help='World target in metres')
    parser.add_argument('--distance', type=finite, help='Camera distance in metres')
    parser.add_argument('--azimuth', type=finite, help='Camera azimuth in degrees')
    parser.add_argument('--elevation', type=finite, help='Camera elevation in degrees (-90 to 90)')
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--export', type=Path, metavar='PATH',
                        help='Compile and save XML referencing local meshes without opening a window')
    output.add_argument('--render', type=Path, metavar='PATH',
                        help='Render the initial scene to a PNG without opening the viewer')
    args = parser.parse_args()
    inspect = bool(args.joint) or any(v is not None for v in (
        args.lookat, args.distance, args.azimuth, args.elevation))
    if inspect and (args.export or args.list):
        parser.error('Joint and camera settings require --render or interactive inspection.')
    if args.distance is not None and args.distance <= 0:
        parser.error('--distance must be positive')
    if args.elevation is not None and not -90 <= args.elevation <= 90:
        parser.error('--elevation must be within [-90, 90] degrees')
    root = args.build_root.resolve()
    built = {}
    for path in sorted(root.glob('*/lab_meshes_extracted/*/articulation.json')):
        manifest = json.loads(path.read_text(encoding='utf-8'))
        if manifest.get('operation_model'):
            built[path.parent.name] = path.parents[2].name
    if not built:
        parser.error(f'No operation models under {root}. Build them with scripts/build_instrument_assets.py.')
    if args.list:
        for kind in sorted(built):
            print(f'{kind:<28} {built[kind]}')
        return
    if args.device_type not in built:
        parser.error('Choose a built device_type from --list.')

    import mujoco

    os.environ['SCIENCEGYM_ASSET_BUILD_ROOT'] = str(root)
    os.environ.pop('SCIENCEGYM_LAB_ASSETS', None)
    xml = build_scene(args.device_type, args.with_g1)
    model = mujoco.MjModel.from_xml_string(xml)
    if inspect or args.render:
        data = mujoco.MjData(model)
        try:
            set_pose(model, data, args.joint)
        except ValueError as error:
            parser.error(str(error))
        mujoco.mj_forward(model, data)
    if args.export or args.render:
        path = (args.export or args.render).resolve()
        suffix = '.xml' if args.export else '.png'
        if path.is_relative_to(ROOT) or path.suffix.lower() != suffix:
            parser.error(f'Write to a {suffix} file outside the source repository.')
        path.parent.mkdir(parents=True, exist_ok=True)
        if args.export:
            path.write_text(xml + '\n', encoding='utf-8')
        else:
            from PIL import Image

            camera = mujoco.MjvCamera()
            mujoco.mjv_defaultFreeCamera(model, camera)
            set_camera(camera, args)
            model.vis.global_.offwidth, model.vis.global_.offheight = 900, 600
            with mujoco.Renderer(model, height=600, width=900) as renderer:
                renderer.update_scene(data, camera=camera)
                Image.fromarray(renderer.render()).save(path)
        print(path)
        return
    # Native Simulate saves snapshots and model dumps in its working directory.
    work = root / built[args.device_type] / 'viewer'
    if work.resolve().is_relative_to(ROOT):
        parser.error('Use an external --build-root for viewer output.')
    work.mkdir(exist_ok=True)
    os.chdir(work)
    import mujoco.viewer

    print(f'Viewer working directory: {work}')
    print('Instrument joints:', ', '.join(model.joint(i).name for i in range(model.njnt)
          if model.joint(i).name.startswith('instrument__')) or 'none')
    if inspect:
        print('Static inspection. Orbit, pan or zoom. Physics integration is off.')
        with mujoco.viewer.launch_passive(model, data) as viewer:
            with viewer.lock():
                set_camera(viewer.cam, args)
            while viewer.is_running():
                viewer.sync()
                time.sleep(1 / 60)
        return
    print('Double-click a movable part, then Ctrl + right-drag to pull. Space pauses or resumes.')
    mujoco.viewer.launch(model)


if __name__ == '__main__':
    main()
