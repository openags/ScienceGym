"""Compare numerical integration on the unchanged external tweezer fixture.

The original coupon and tool contact surfaces stay intact. The fixed heel and
imposed finger loads are component-test conditions, never robot actuation.
Only the integrator and declared timestep vary; no runtime model is changed.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from check_reduced_tool_contact_response import fixture,run
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['screen','source','output']:p.add_argument(name,type=Path)
    a=p.parse_args();manifest=json.loads((a.screen/'review.json').read_text())
    assert sha(a.source)==manifest['source_world_sha256']
    a.output.mkdir(parents=True,exist_ok=False);records=[];traces={}
    for name in [Path(__file__).name,'check_reduced_tool_contact_response.py']:
        (a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    for model in ['source_component','candidate_06']:
        component=a.screen/(model+'.xml')
        expected=manifest['source_component_sha256'] if model=='source_component' else next(
            row['world_sha256'] for row in manifest['candidates'] if row['requested_coordinates_per_arm']==6)
        assert sha(component)==expected
        for period in [.0000125,.000025,.0001]:
            name=f'{model}_implicitfast_{period:.8f}';file=a.output/(name+'.xml')
            fixture(component,a.source,file,period)
            original=mujoco.MjModel.from_xml_path(str(file));tree=ET.parse(file)
            before=sha(file);tree.find('option').set('integrator','implicitfast');tree.write(file,encoding='unicode')
            candidate=mujoco.MjModel.from_xml_path(str(file))
            fields=['geom_pos','geom_quat','geom_size','geom_contype','geom_conaffinity','geom_solref','geom_solimp',
                'geom_friction','body_mass','body_inertia','jnt_stiffness','dof_damping','mesh_vert','mesh_face',
                'pair_geom1','pair_geom2','pair_solref','pair_solimp','pair_friction']
            preserved={key:bool(np.array_equal(getattr(original,key),getattr(candidate,key))) for key in fields}
            assert all(preserved.values());del original,candidate
            row,trace=run(file,13);row.update(model=model,integrator='implicitfast',world_sha256=sha(file),
                original_fixture_sha256=before,physical_parameters_preserved=preserved)
            records.append(row);traces[name]=trace
            np.savez_compressed(a.output/'traces.npz',**traces)
            report=dict(scope=__doc__,complete=len(records)==6,rows=records,
                source_screen_sha256=sha(a.screen/'review.json'),source_model_sha256=sha(a.source),
                source_sha256={name:sha(a.output/name) for name in [Path(__file__).name,'check_reduced_tool_contact_response.py']},
                traces_sha256=sha(a.output/'traces.npz'),fixture_only=True,source_contact_bounds_changed=False,
                robot_executed=False,selected_runtime_model_changed=False,complete_demo_qualified=False)
            (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps({key:value for key,value in row.items() if key!='physical_parameters_preserved'}),flush=True)


if __name__=='__main__':main()
