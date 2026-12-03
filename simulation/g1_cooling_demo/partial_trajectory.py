"""Keep interrupted long runs diagnosable without treating checkpoints as success.

Chunks are write-once recorded state/control evidence, not restart states. The
normal complete trace and independent replay remain required for qualification.
"""
import json
import os
from pathlib import Path

import numpy as np

from device_contact_scope import sha


class PartialTrajectory:
    def __init__(self, folder, contract_sha256):
        self.folder=Path(folder);self.folder.mkdir(exist_ok=False)
        self.sample_offset=0;self.control_offset=0;self.sensor_offset=0
        self.manifest=dict(contract_sha256=contract_sha256,chunks=[],resumable_episode=False,
            qualified_complete_experiment=False,scope=__doc__)

    def flush(self,samples,controls,timesteps,phases,keys,sensors,time_s):
        if len(controls)==self.control_offset:return
        index=len(self.manifest['chunks']);file=self.folder/f'chunk_{index:05d}.npz'
        if file.exists():raise FileExistsError(file)
        values=dict(samples=np.asarray(samples[self.sample_offset:]),
            motor_controls=np.asarray(controls[self.control_offset:]),
            native_timestep_s=np.asarray(timesteps[self.control_offset:]),
            phase=np.asarray(phases[self.sample_offset:],dtype=int),
            active_key=np.asarray(keys[self.control_offset:],dtype=int))
        if len(sensors)>self.sensor_offset:
            for name in sensors[0]:values['station_sensor_'+name]=np.asarray([p[name] for p in sensors[self.sensor_offset:]])
        temp=file.with_suffix('.tmp.npz');np.savez_compressed(temp,**values);os.replace(temp,file)
        self.manifest['chunks'].append(dict(path=file.name,sha256=sha(file),through_time_s=float(time_s),
            sample_rows=[self.sample_offset,len(samples)],control_rows=[self.control_offset,len(controls)],
            station_sensor_rows=[self.sensor_offset,len(sensors)]))
        self.sample_offset=len(samples);self.control_offset=len(controls);self.sensor_offset=len(sensors)
        target=self.folder/'manifest.json';temp=target.with_suffix('.tmp')
        temp.write_text(json.dumps(self.manifest,indent=2)+'\n');os.replace(temp,target)
