"""Screen passive tool reductions against the existing inferred beam model.

The visual/contact meshes, material parameters and body inertias stay intact.
Only a copy of the tool is fixed at its heel for a mechanical component test.
Candidate spring coordinates approximate the source compliance at finger and
tip interfaces; no sample contact or robot execution is qualified here.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.linalg import eigh
from scipy.optimize import nnls

from device_contact_scope import sha


def component(source):
    root=ET.parse(source).getroot()
    tool=deepcopy(root.find(".//body[@name='tweezer']"))
    tool.set('pos','0 0 0');tool.set('quat','1 0 0 0')
    tool.attrib.pop('sleep',None)
    tool.remove(tool.find('freejoint'))
    meshes={g.get('mesh') for g in tool.iter('geom') if g.get('mesh')}
    result=ET.Element('mujoco',model='inferred_tweezer_reduction_screen')
    compiler=deepcopy(root.find('compiler'));result.append(compiler)
    option=deepcopy(root.find('option'));option.set('gravity','0 0 0')
    flag=option.find('flag')
    if flag is None:flag=ET.SubElement(option,'flag')
    flag.set('contact','disable');result.append(option)
    for default in root.findall('default'):result.append(deepcopy(default))
    asset=ET.SubElement(result,'asset')
    # Keep materials/textures referenced by defaults as well as tool meshes.
    for node in root.find('asset'):
        if node.tag!='mesh' or node.get('name') in meshes:asset.append(deepcopy(node))
    ET.SubElement(result,'worldbody').append(tool)
    return result


def channels(model,side):
    data=mujoco.MjData(model);mujoco.mj_forward(model,data)
    indices=[7,9,11,13,22];values=[];labels=[]
    for index in indices:
        geom=model.geom(f'{side}_steel_arm_{index:02d}').id
        mid=int(model.geom_dataid[geom]);start=int(model.mesh_vertadr[mid]);count=int(model.mesh_vertnum[mid])
        local=model.mesh_vert[start:start+count]
        vertices=local@data.geom_xmat[geom].reshape(3,3).T+data.geom_xpos[geom]
        # Terminal interface is the actual distal edge; other interfaces are
        # declared surface midpoints spanning the source finger grasp region.
        world=vertices.mean(0) if index!=22 else vertices[vertices[:,0]<=vertices[:,0].min()+1e-5].mean(0)
        jp,jr=np.zeros((3,model.nv)),np.zeros((3,model.nv))
        mujoco.mj_jac(model,data,jp,jr,world,int(model.geom_bodyid[geom]))
        values.append(jp[1]);labels.append(f'normal_translation_{index:02d}')
        if index==22:
            values.append(.01*jr[2]);labels.append('terminal_angle_scaled_by_10mm')
    return np.asarray(values),labels


def mechanics(model):
    data=mujoco.MjData(model);mujoco.mj_forward(model,data)
    mass=np.empty((model.nv,model.nv));mujoco.mj_fullM(model,data,mass)
    stiffness=model.jnt_stiffness.copy()
    frequencies=np.sqrt(np.maximum(0.,eigh(np.diag(stiffness),mass,eigvals_only=True)))
    return dict(passive_coordinates=model.nv,minimum_frequency_rad_s=float(frequencies.min()),
                maximum_frequency_rad_s=float(frequencies.max()))


def sparse_fit(matrix,count,excluded):
    target=matrix@np.ones(matrix.shape[1]);selected=[];weights=None
    for _ in range(count):
        best=None
        for index in range(matrix.shape[1]):
            if index in selected or index in excluded:continue
            candidate=selected+[index];w,error=nnls(matrix[:,candidate],target,maxiter=1000)
            if best is None or error<best[0]:best=(error,index,w)
        error,index,weights=best;selected.append(index)
    return selected,weights,float(error/np.linalg.norm(target))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--counts',nargs='+',type=int,default=[4,6,8,10])
    parser.add_argument('--exclude-indices',nargs='*',type=int,default=[])
    args=parser.parse_args()
    if any(n<2 or n>22 for n in args.counts):parser.error('Use 2 to 22 passive coordinates per arm')
    if any(i<0 or i>22 for i in args.exclude_indices) or max(args.counts)>23-len(set(args.exclude_indices)):
        parser.error('Invalid candidate-coordinate exclusions')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    root=component(args.source.resolve());ET.indent(root)
    ET.ElementTree(root).write(out/'source_component.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    source=mujoco.MjModel.from_xml_path(str(out/'source_component.xml'))
    assert source.nv==46 and source.nu==source.neq==0
    J,labels=channels(source,'negative');J=J[:,:23]
    spring=source.jnt_stiffness[:23];contributions=np.einsum('ij,kj,j->ikj',J,J,1/spring)
    compliance=contributions.sum(axis=2)
    scale=np.sqrt(np.outer(np.diag(compliance),np.diag(compliance)))
    assert np.all(scale>0.)
    matrix=(contributions/scale[:,:,None]).reshape((-1,23))
    sd=mujoco.MjData(source);mujoco.mj_forward(source,sd)
    reports=[]
    for count in args.counts:
        selected,weights,error=sparse_fit(matrix,count,set(args.exclude_indices))
        fitted={index:float(spring[index]/weight) for index,weight in zip(selected,weights) if weight>1e-10}
        candidate=deepcopy(root)
        for side in ['negative','positive']:
            for index in range(23):
                body=candidate.find(f".//body[@name='{side}_beam_{index:02d}']")
                joint=body.find('joint')
                if index not in fitted:body.remove(joint)
                else:
                    ratio=float(joint.get('damping'))/float(joint.get('stiffness'))
                    joint.set('stiffness',str(fitted[index]));joint.set('damping',str(ratio*fitted[index]))
        name=f'candidate_{count:02d}.xml';ET.ElementTree(candidate).write(out/name,encoding='unicode')
        model=mujoco.MjModel.from_xml_path(str(out/name));data=mujoco.MjData(model);mujoco.mj_forward(model,data)
        CJ,_=channels(model,'negative');C=(CJ/model.jnt_stiffness)@CJ.T
        checks={key:bool(np.array_equal(getattr(source,key),getattr(model,key))) for key in [
            'geom_bodyid','geom_type','geom_dataid','geom_size','geom_pos','geom_quat','geom_friction',
            'geom_solref','geom_solimp','geom_contype','geom_conaffinity','geom_rgba','mesh_vert','mesh_face',
            'body_mass','body_inertia','body_ipos','body_iquat']}
        checks.update(rest_geometry_preserved=bool(np.max(abs(data.geom_xpos-sd.geom_xpos))<1e-12),
            passive_only=model.nu==model.neq==0,positive_springs=bool(np.all(model.jnt_stiffness>0.)))
        report=dict(requested_coordinates_per_arm=count,selected_indices=sorted(fitted),
            geometry_and_material_checks=checks,world_sha256=sha(out/name),
            maximum_scaled_compliance_error=float(np.max(abs(C-compliance)/scale)),
            relative_scaled_frobenius_error=error,mechanics=mechanics(model),
            nonlinear_closure_tested=False,contact_tested=False,adopted=False)
        reports.append(report);print(json.dumps(report),flush=True)
    report=dict(scope=__doc__,source_world_sha256=sha(args.source),source_component_sha256=sha(out/'source_component.xml'),
        script_sha256=sha(__file__),source_mechanics=mechanics(source),channel_labels=labels,
        source_compliance=compliance.tolist(),candidates=reports,
        excluded_coordinate_indices=args.exclude_indices,
        fit_is_to_inferred_simulation_not_hardware=True,robot_execution=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
