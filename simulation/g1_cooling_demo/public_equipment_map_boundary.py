"""Validate the explicitly declared fixed-equipment addition before isolation."""
import json
from pathlib import Path

from device_contact_scope import sha


def validate(model,public_model_path,manifest_path):
    from build_public_static_equipment_map import FIXED_EQUIPMENT_BODIES
    path=Path(manifest_path);manifest=json.loads(path.read_text())
    if not manifest.get('passed') or not all(manifest['checks'].values()):raise ValueError('Public map checks did not pass')
    if manifest['world_sha256']!=sha(public_model_path):raise ValueError('Static-map manifest belongs to different model bytes')
    if manifest.get('live_physical_state_read') is not False or manifest.get('loose_asset_positions_exported') is not False:
        raise ValueError('Only declared fixed equipment may enter the public map')
    roots=set(manifest['declared_fixed_equipment_bodies'])
    if not roots or not roots<=FIXED_EQUIPMENT_BODIES:raise ValueError('Unrecognized fixed-equipment declaration')
    names={model.body(b).name for b in range(model.nbody)}
    if names!=set(manifest['original_public_body_names'])|set(manifest['added_bodies']):
        raise ValueError('Body inventory differs from the declared static map')
    if any(getattr(model,k)!=v for k,v in manifest['robot_dimensions'].items()):raise ValueError('Public map changed robot dimensions')
    for name in manifest['added_bodies']:
        b=model.body(name).id;root=b
        while root:
            if model.body_jntnum[root]:raise ValueError('Equipment map contains an articulated or free object')
            parent=int(model.body_parentid[root])
            if parent==0:break
            root=parent
        if model.body(root).name not in roots:raise ValueError('Equipment body is outside an approved fixed root')
    return dict(passed=True,manifest_sha256=sha(path),public_model_sha256=manifest['world_sha256'],
        declared_fixed_equipment_bodies=sorted(roots),added_fixed_bodies=len(manifest['added_bodies']),
        live_object_state_available=False,loose_asset_positions_exported=False)
