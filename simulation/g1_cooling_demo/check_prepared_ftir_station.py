"""Check prepared external services against original geometry and cover motion."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha

SOURCE_BYTES = Path(__file__).read_bytes()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();scene,out=a.scene.resolve(),a.output.resolve()
    b=json.loads((scene/'binding.json').read_text());prep=json.loads((scene/'prepared_station.json').read_text())
    assert b['world_sha256']==sha(scene/'world.xml') and b['prepared_station_sha256']==sha(scene/'prepared_station.json')
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    state=json.loads((scene/'initial_state.json').read_text());d.qpos[:]=state['qpos'];d.qvel[:]=state['qvel']
    old_count=m.ngeom-prep['added_geoms']
    new=np.flatnonzero((m.geom_contype!=0)&(np.arange(m.ngeom)>=old_count))
    old=np.flatnonzero(((m.geom_contype!=0)|(m.geom_conaffinity!=0))&(np.arange(m.ngeom)<old_count))
    declared_mating={
        'ftir_power_bench_plug':{'lab_part_2339','lab_part_2340'},
        'ftir_usb_bench_plug':{'lab_part_2341','lab_part_2342'},
        'ftir_pike_detector_plug':{'lab_part_2424','lab_part_2425','lab_part_2426','lab_part_2427','lab_part_2428'},
        'ftir_nicolet_detector_plug':{'lab_part_'+str(i) for i in range(2263,2283)},
        'ftir_wall_outlet_face':{'lab_part_1828','lab_part_1829'},
    }
    pairs={};violations=[];minimum=1.;connector_overlaps=[];query_count=0
    cable_endpoints={
        'ftir_detector_lead':{'ftir_pike_detector_plug','ftir_nicolet_detector_plug'},
        'ftir_usb_lead':{'ftir_usb_bench_plug','ftir_usb_pc_plug'},
        'ftir_power_dc_lead':{'ftir_power_bench_plug','ftir_power_supply_case'},
        'ftir_power_ac_lead':{'ftir_power_supply_case','ftir_spectrometer_mains_plug'},
        'ftir_pc_ac_lead':{'ftir_pc_adapter_case','ftir_pc_mains_plug'},
        'ftir_pc_dc_lead':{'ftir_pc_adapter_case','ftir_power_pc_plug'},
        'ftir_wall_mains_lead':{'ftir_power_strip_case','ftir_wall_plug'},
    }
    hinge=m.joint('nicolet_cover_hinge').id
    descendants={int(m.jnt_bodyid[hinge])}
    for body in range(m.nbody):
        if int(m.body_parentid[body]) in descendants:descendants.add(body)
    cover=np.array([g for g in old if int(m.geom_bodyid[g]) in descendants],dtype=int)
    for index,angle in enumerate(np.linspace(0.,-1.09,65)):
        d.joint('nicolet_cover_hinge').qpos[0]=angle;mujoco.mj_forward(m,d)
        targets=old if index==0 else cover
        for g in new:
            distances=np.linalg.norm(d.geom_xpos[targets]-d.geom_xpos[g],axis=1)-m.geom_rbound[targets]-m.geom_rbound[g]
            for h in targets[distances<.002]:
                distance=float(mujoco.mj_geomDistance(m,d,int(g),int(h),.002,None));query_count+=1
                if distance>=.002:continue
                names=(m.geom(int(g)).name,m.geom(int(h)).name)
                if names[1] in declared_mating.get(names[0],set()):
                    if distance<0 and index==0:connector_overlaps.append(dict(parts=names,distance_m=distance))
                    continue
                minimum=min(minimum,distance)
                row=pairs.setdefault(names,dict(minimum_distance_m=distance,cover_angle_rad=float(angle)))
                if distance<row['minimum_distance_m']:row.update(minimum_distance_m=distance,cover_angle_rad=float(angle))
                if distance<-.00002 and len(violations)<100:
                    violations.append(dict(parts=names,distance_m=distance,cover_angle_rad=float(angle)))
        if index%16==0:print(json.dumps(dict(cover_sample=index,violations=len(violations))),flush=True)
    cable_violations=[]
    for g in new:
        body=m.body(int(m.geom_bodyid[g])).name
        if body not in cable_endpoints:continue
        targets=np.array([h for h in new if m.geom_bodyid[h]!=m.geom_bodyid[g]],dtype=int)
        distances=np.linalg.norm(d.geom_xpos[targets]-d.geom_xpos[g],axis=1)-m.geom_rbound[targets]-m.geom_rbound[g]
        for h in targets[distances<.002]:
            if m.geom(int(h)).name in cable_endpoints[body]:continue
            distance=float(mujoco.mj_geomDistance(m,d,int(g),int(h),.002,None));query_count+=1
            if distance<-.00002:
                cable_violations.append(dict(parts=[m.geom(int(g)).name,m.geom(int(h)).name],distance_m=distance))
    connector_pairs=[('ftir_power_bench_plug','lab_part_2340'),('ftir_usb_bench_plug','lab_part_2342'),
        ('ftir_pike_detector_plug','lab_part_2428'),('ftir_nicolet_detector_plug','lab_part_2267'),
        ('ftir_usb_pc_plug','ftir_pc_chassis'),('ftir_power_pc_plug','ftir_pc_chassis'),
        ('ftir_wall_plug','ftir_wall_outlet_face')]
    connections=[]
    for first,second in connector_pairs:
        distance=float(mujoco.mj_geomDistance(m,d,m.geom(first).id,m.geom(second).id,.01,None))
        connections.append(dict(parts=[first,second],distance_m=distance,passed=abs(distance)<.0005))
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    report=dict(scope=__doc__,passed_prepared_geometry=not violations and not cable_violations and all(x['passed'] for x in connections),
        world_sha256=sha(scene/'world.xml'),prepared_station_sha256=sha(scene/'prepared_station.json'),
        source_sha256=sha(out/Path(__file__).name),original_collision_geoms=len(old),added_collision_geoms=len(new),
        cover_configurations_checked=65,geometry_queries=query_count,minimum_unintended_clearance_m=minimum,
        first_violations=violations,near_pairs=[dict(parts=k,**v) for k,v in pairs.items()],
        declared_connector_mating_overlaps=connector_overlaps,connector_pin_fit_verified=False,
        external_connector_envelope_connections=connections,
        static_cable_crossings_checked=True,cable_crossing_violations=cable_violations,robot_trajectories_rechecked=False,
        readiness_qualified=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    # Views use the original full laboratory, including every original visible geom.
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start,h,w,c=m.tex_adr[i],m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
        pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    views={
        'station':dict(lookat=[6.65,-5.95,.95],distance=2.4,azimuth=205,elevation=-30,angle=0.),
        'services':dict(lookat=[7.0,-6.15,.8],distance=1.8,azimuth=45,elevation=-48,angle=0.),
        'detector_cable':dict(lookat=[6.365,-5.49,1.065],distance=.35,azimuth=25,elevation=-50,angle=-1.09),
    }
    images={}
    try:
        for name,settings in views.items():
            d.qpos[:]=state['qpos'];d.joint('nicolet_cover_hinge').qpos[0]=settings['angle'];mujoco.mj_forward(m,d)
            camera=mujoco.MjvCamera()
            for key,value in settings.items():
                if key=='angle':continue
                if key=='lookat':camera.lookat[:]=value
                else:setattr(camera,key,value)
            renderer.update_scene(d,camera=camera,scene_option=option)
            path=out/(name+'.png');Image.fromarray(renderer.render()).save(path);images[path.name]=sha(path)
    finally:renderer.close()
    (out/'render_receipt.json').write_text(json.dumps(dict(world_sha256=sha(scene/'world.xml'),
        initial_state_sha256=sha(scene/'initial_state.json'),views=views,images=images,
        authored_geometry_inspection=True,executed_robot_trajectory=False),indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_prepared_geometry'],violations=violations[:8],cable_violations=cable_violations[:12])),flush=True)
    raise SystemExit(0 if report['passed_prepared_geometry'] else 1)


if __name__=='__main__':main()
