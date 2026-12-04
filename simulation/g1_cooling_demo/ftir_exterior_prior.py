"""Register unposed commercial exterior geometry from four observed key caps.

No scene model, device joint, world placement or evaluator input is accepted.
Occluded housing surfaces are a declared geometric prior, not depth detections.
"""
import numpy as np
import trimesh

LABELS=['SAMPLE','BACKGROUND','OK / ENTER','STOP']
FIELDS={'keys','normal'}|{'housing_'+str(i)+'_'+kind for i in range(2) for kind in ['vertices','faces']}


def frame(row,normal):
    normal=np.asarray(normal,dtype=float);normal/=np.linalg.norm(normal)
    row=np.asarray(row,dtype=float);row-=normal*(normal@row);row/=np.linalg.norm(row)
    return np.column_stack([row,np.cross(normal,row),normal])


def register(path,detection):
    with np.load(path,allow_pickle=False) as source:
        if set(source.files)!=FIELDS:raise ValueError('Unexpected exterior-prior input fields')
        arrays={k:source[k].copy() for k in source.files}
    keys=arrays['keys'];observed=np.array([detection['buttons'][label] for label in LABELS])
    if keys.shape!=(4,3) or observed.shape!=(4,3) or not np.isfinite(np.r_[keys,observed]).all():
        raise ValueError('Invalid observed key landmarks')
    rotation=frame(observed[-1]-observed[0],detection['outward_normal'])@frame(keys[-1]-keys[0],arrays['normal']).T
    translation=observed.mean(axis=0)-rotation@keys.mean(axis=0)
    residual=float(np.linalg.norm(keys@rotation.T+translation-observed,axis=1).max())
    if residual>.001:raise ValueError('Observed keys do not register to the declared housing prior')
    meshes={}
    for i in range(2):
        name='registered_exterior_'+str(i)
        vertices=arrays['housing_'+str(i)+'_vertices']@rotation.T+translation
        meshes[name]=trimesh.Trimesh(vertices=vertices,faces=arrays['housing_'+str(i)+'_faces'],process=False)
    return meshes,dict(source='unposed_source_housings_registered_from_native_key_observations',
        maximum_landmark_residual_m=residual,rotation=rotation.tolist(),translation_m=translation.tolist(),
        observed_complete_housing=False,device_state_input=False)
