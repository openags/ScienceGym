"""Run a sensor-only FTIR policy. Scoring is a separate native replay."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shlex
import subprocess
import sys

import mujoco
import numpy as np

from isolation import namespace_prefix
from laboratory_actuation import ftir_motor_ids
from native_chain_replay import NativeChain, episode_budget_steps, sha, state
from observations import robot_joints
from policy_io import encode_array, exchange
from tool_cameras import ToolCameras


class Sensors:
    """Only public measurements cross the host/actor boundary."""
    def __init__(self, m):
        motors = ftir_motor_ids(m)
        joints = m.actuator_trnid[motors, 0]
        if m.nu != 44 or set(joints) != set(robot_joints(m)):
            raise ValueError('Expected robot encoders for exactly the 43 motor joints')
        names = [m.joint(int(j)).name for j in joints]
        self.bounds = m.actuator_ctrlrange[motors].copy()
        if not np.all(m.actuator_ctrllimited[motors]) or not np.all(self.bounds[:,0]<self.bounds[:,1]):
            raise ValueError('Motor torque bounds missing')
        self.metadata = dict(sensor_joint_names=names, motor_joint_names=names,
                             motor_actuator_names=[m.actuator(int(i)).name for i in motors],
                             torque_range_nm=self.bounds.tolist(), control_period_s=.001,
                             camera_period_s=.2, camera_size_hw=[480,640])
        self.position = [m.sensor(name+'_encoder').adr[0] for name in names]
        self.velocity = [m.sensor(name+'_velocity').adr[0] for name in names]

    def packet(self, d, cameras, tick):
        frame = cameras.read(d) if tick%200==0 else None
        packet = dict(time_s=float(d.time),
                      joint_position=encode_array(d.sensordata[self.position]),
                      joint_velocity=encode_array(d.sensordata[self.velocity]),
                      imu_quaternion=encode_array(d.sensor('imu_orientation').data),
                      imu_gyro=encode_array(d.sensor('imu_angular_velocity').data),
                      head_rgb=encode_array(frame['head_rgb']) if frame else None,
                      head_depth=encode_array(frame['head_depth']) if frame else None)
        if tick==0:
            packet['metadata'] = self.metadata
        return packet

    def command(self, response):
        if set(response)!={'torque','done'} or type(response['done']) is not bool:
            raise ValueError('Expected torque and boolean done only')
        values = response['torque']
        if not isinstance(values,list) or len(values)!=43 or any(type(x) not in (float,int) for x in values):
            raise ValueError('Expected an array of 43 numbers')
        torque = np.asarray(values,dtype=float)
        if (not np.isfinite(torque).all() or np.any(torque<self.bounds[:,0])
                or np.any(torque>self.bounds[:,1])):
            raise ValueError('Nonfinite or out-of-range torque')
        return torque,response['done']


def drive(process, recorder, sensors, cameras, ticks, timeout_s):
    for i in range(ticks):
        packet = sensors.packet(recorder.data,cameras,i)
        if i%200==0:
            recorder.capture(None,'head_rgbd')
        torque,done = sensors.command(exchange(process,packet,timeout_s))
        recorder.policy_step(torque)
        if np.any(recorder.data.warning.number):
            raise RuntimeError('Native solver warning')
        if done:
            return 'policy_stop'
    return 'budget_exhausted'


def private_cache(root, policy, public, model_cache=None):
    cache = (model_cache or root.parent/'native_models').resolve()
    for mount in (policy,public,Path(sys.prefix),Path(sys.base_prefix),Path('/usr'),Path('/lib'),Path('/lib64')):
        mount = mount.resolve()
        if root.is_relative_to(mount) or cache.is_relative_to(mount):
            raise ValueError('Actor mount would expose the private episode or model cache')
    return cache


def actor_command(policy, public, contract, sensors):
    """Bind an already prepared public model. No copying or binding of the plant."""
    if not (policy/'main.py').is_file():
        raise FileNotFoundError(policy/'main.py')
    if policy.is_relative_to(public) or public.is_relative_to(policy):
        raise ValueError('Supply separate policy and public model directories')
    world = public/'world.xml'
    receipt = json.loads((public.parents[1]/'actor_isolation.json').read_bytes())
    declaration = contract['public_static_equipment_map']
    if (receipt['passed'] is not True or receipt['bundled_model_sha256']!=sha(world)
            or receipt['source_model_sha256']!=declaration['public_model_sha256']
            or declaration['live_object_state_available'] is not False):
        raise ValueError('Public model is not the declared isolated bundle')
    model = mujoco.MjModel.from_xml_path(str(world))
    motors = ftir_motor_ids(model)
    free = np.flatnonzero(model.jnt_type==mujoco.mjtJoint.mjJNT_FREE)
    if (model.nu!=43 or model.njnt!=44 or len(free)!=1
            or model.jnt_bodyid[free[0]]!=model.body('pelvis').id
            or [model.actuator(int(i)).name for i in motors]!=sensors.metadata['motor_actuator_names']):
        raise ValueError('Expected the same floating G1 and 43 robot motors only')
    command = namespace_prefix(policy,public)
    # The older actor bundle can also contain reference policy weights and CAD.
    for item in public.iterdir():
        if item.name not in {'world.xml','meshes','textures'}:
            if not item.is_dir() or item.is_symlink():
                raise ValueError('Unexpected additional file in the public model directory')
            command += ['--tmpfs','/model/'+item.name]
    return command+[sys.executable,'-B','-u','/actor/main.py']


def run(root, policy, public, budget_s, response_timeout_s, *, model_cache=None):
    root,policy,public = root.resolve(),policy.resolve(),public.resolve()
    cache = private_cache(root,policy,public,model_cache)
    if not np.isfinite(response_timeout_s) or response_timeout_s<=0:
        raise ValueError('Expected a finite positive reply timeout')
    if (root/'native_chain.zip').exists():
        raise FileExistsError('Use a fresh episode directory')
    contract = json.loads((root/'contract.json').read_bytes())
    ticks = episode_budget_steps(contract,budget_s)//80
    if ticks<1 or sha(root/'world.xml')!=contract['model_sha256']:
        raise ValueError('Missing control interval or mismatched plant')
    # In a comparison, resolve mesh paths against the shared prepared XML.
    model = mujoco.MjModel.from_xml_path(str((root/'world.xml').resolve()))
    sensors = Sensors(model)
    command = actor_command(policy,public,contract,sensors)
    data = mujoco.MjData(model)
    workers = contract['physics_worker_threads']
    if workers:
        mujoco.mju_threadpool(data,workers)
    data.qpos[:] = contract['initial_qpos']
    data.qvel[:] = contract['initial_qvel']
    before = state(model,data)
    mujoco.mj_forward(model,data)
    environment = dict(PATH='/usr/bin:/bin',MUJOCO_GL='egl',OPENBLAS_NUM_THREADS='1',
                       PYTHONNOUSERSITE='1',TMPDIR='/tmp')
    with closing(ToolCameras(model)) as cameras:
        recorder = NativeChain(root,model,data,workers,before,budget_s=budget_s)
        recorder.meta['policy_interface'] = dict(sensors.metadata,task_scored=False,entry_sha256=sha(policy/'main.py'),
                                                public_xml_sha256=sha(public/'world.xml'))
        with closing(recorder.stream), closing(recorder.archive):
            with subprocess.Popen(command,env=environment,stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE,bufsize=0) as process:
                try:
                    reason = drive(process,recorder,sensors,cameras,ticks,response_timeout_s)
                finally:
                    process.stdin.close()
                    try:
                        process.wait(timeout=1.)
                    except subprocess.TimeoutExpired:
                        process.kill()
            recorder.finish(model_cache=cache)
        return dict(recorded=True,termination=reason,native_steps=recorder.steps,
                    budget_s=budget_s,task_scored=False,archive='native_chain.zip',
                    model_cache=str(cache),mjb_sha256=recorder.meta['mjb_sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path,help='Fresh directory containing the prepared task inputs')
    parser.add_argument('policy_dir',type=Path,help='Self-contained policy directory containing main.py')
    parser.add_argument('public_model_dir',type=Path,help='Prepared actor_bundle/model with sibling root actor_isolation.json')
    parser.add_argument('--budget-s',type=float,required=True)
    parser.add_argument('--response-timeout-s',type=float,default=10.)
    parser.add_argument('--model-cache',type=Path,help='Private shared MJB directory (default ROOT/../native_models)')
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir():
        parser.error('Expected a prepared episode directory')
    try:
        result = run(root,args.policy_dir,args.public_model_dir,args.budget_s,args.response_timeout_s,
                     model_cache=args.model_cache)
    except Exception as exc:
        result = dict(recorded=False,task_scored=False,error=type(exc).__name__,detail=str(exc)[:512])
    (root/'policy_record.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    if not result['recorded']:
        print(json.dumps(result),file=sys.stderr)
        raise SystemExit(1)
    print('Unscored. Replay:',shlex.join(['python','native_chain_replay.py',str(root/'native_chain.zip'),
          str(root/'result.json'),'--evidence',str(root),'--budget-s',str(args.budget_s),
          '--model-cache',result['model_cache']]))


if __name__=='__main__':
    main()
