"""Check compiled model invariants across an explicit key-contact revision.

Native pairs are identified by their two geom names, since existing pairs may
be unnamed and MuJoCo sorts pairs at compilation. No manipulation is credited.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['before','after','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();paths=[a.before.resolve(),a.after.resolve()]
    contracts=[json.loads((p/'contract.json').read_text()) for p in paths]
    for p,c in zip(paths,contracts):
        assert sha(p/'world.xml')==c['model_sha256']
        load(c['collision_plugins'],c['source_sha256']['frozen_collision_plugins.py'])
    models=[mujoco.MjModel.from_xml_path(str(p/'world.xml')) for p in paths]
    fields=['body_parentid','body_mass','body_inertia','body_ipos','body_iquat','body_pos','body_quat',
        'geom_type','geom_dataid','geom_pos','geom_quat','geom_size','geom_friction','geom_contype',
        'geom_conaffinity','geom_solref','geom_solimp','mesh_vert','mesh_face','jnt_range',
        'jnt_stiffness','jnt_solref','jnt_solimp','dof_damping','dof_frictionloss',
        'actuator_ctrlrange','actuator_gear']
    checks={n:np.array_equal(getattr(models[0],n),getattr(models[1],n)) for n in fields}
    checks['same_acceptance']=contracts[0]['physical_acceptance']==contracts[1]['physical_acceptance']
    checks['same_initial_state']=all(contracts[0][n]==contracts[1][n] for n in ['initial_qpos','initial_qvel'])
    pair_fields=['pair_friction','pair_solref','pair_solimp','pair_dim','pair_margin','pair_gap']
    def pairs(m):
        result={}
        for i in range(m.npair):
            key=tuple(sorted(m.geom(int(g)).name for g in [m.pair_geom1[i],m.pair_geom2[i]]))
            if key in result:raise ValueError('Duplicate native interface')
            result[key]={n:np.array(getattr(m,n)[i]) for n in pair_fields}
        return result
    old,new=map(pairs,models)
    checks['all_original_pairs_preserved']=all(k in new and all(np.array_equal(v[n],new[k][n])
        for n in pair_fields) for k,v in old.items())
    revision=contracts[1]['key_contact_revision']
    expected={tuple(sorted([v['geom1'],v['geom2']])) for v in revision['interfaces']}
    checks['only_declared_four_interfaces_added']=len(expected)==4 and set(new)-set(old)==expected
    m=models[1]
    for i,values in enumerate(revision['interfaces']):
        cap=m.geom(values['geom2']).id;key=tuple(sorted([values['geom1'],values['geom2']]))
        checks['cap_solver_preserved_'+str(i)]=np.array_equal(new[key]['pair_solref'],m.geom_solref[cap]) and np.array_equal(new[key]['pair_solimp'],m.geom_solimp[cap])
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        world_sha256=[sha(p/'world.xml') for p in paths],contract_sha256=[sha(p/'contract.json') for p in paths],
        checker_sha256=sha(out/Path(__file__).name),qualified_key_operation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
