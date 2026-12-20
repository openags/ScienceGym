"""Export all authored parts, including Blender curves and lettering, to GLB."""
import bpy
import hashlib
import json
import sys
from pathlib import Path
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
from interaction_geometry import BUILD, PIN_SIGNALS
from keithley2000 import ROOT_ID, PAIRS, FACE, DEPTH
from manual_polarizer import POLARIZER, check_polarizer
from baseline_lids import check_lids
from ambient_probe import check_ambient
from hobo_u30 import LOGGER, check_logger
from khr_heaters import check_heaters, RADIUS, THICKNESS, LEAD
from pe_storage import check_storage
from coating_station import check_station
from calibration_bath import check_calibration
from carrier import check_carrier
from witness_holders import check_witnesses
from stock_holders import check_stock
from integratir_aluminum import check_integratir
from compact_glb import compact


def check_interfaces(native):
    """Cast against all visible, evaluated surfaces of the saved assembly."""
    scene=bpy.context.scene
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    usb=scene.objects['MCC_USB_TC']

    def hit(pos,axis,assembly=usb):
        pt=assembly.matrix_world @ Vector(pos)
        direction=assembly.matrix_world.to_3x3() @ Vector(axis)
        ok,xyz,_,_,obj,_=scene.ray_cast(graph,pt,direction,distance=.03)
        return (obj.name,(xyz-pt).length) if ok else (None,0.)

    # Test the socket lumen and both rim walls so a missing shell cannot pass.
    case,depth=hit((.070,-.01025,.0175),(-1,0,0))
    rim=[hit((.070,-.01025+dy,.0175),(-1,0,0)) for dy in (-.006,.006)]
    shell_open=(case=='MCC_USB_TC__case' and all(
        name=='MCC_USB_TC__USB_B' and depth-dist>.009 for name,dist in rim))
    checks=[]
    for pin,signal in PIN_SIGNALS.items():
        tag='MCC_USB_TC__pin_%02d'%pin
        body=scene.objects[tag]
        x,y,z=body.location
        sign=1 if y>0 else -1
        # Compare the open axis with the actual lip of the metal wire liner.
        rear,depth=hit((x,sign*.050,z),(0,-sign,0))
        liners=[hit((x+dx,sign*.050,z),(0,-sign,0)) for dx in (-.00123,.00123)]
        wire_open=(rear==tag and all(name==tag+'_wire_entry' and depth-dist>.008
                                      for name,dist in liners))
        screw=scene.objects[tag+'_screw']
        driver=[hit(screw.location+screw.rotation_euler.to_matrix()@Vector((0,dy,.006)),(0,0,-1))
                for dy in (0,-.00075,.00075)]
        recess=driver[0][1]-max(driver[1][1],driver[2][1])
        if any(name!=screw.name for name,_ in driver):
            recess=0.
        checks.append(dict(pin=pin,signal=signal,wire_entry_axis_open=wire_open,
                           wire_entry_depth_m=depth-max(d for _,d in liners),
                           driver_slot_recess_m=recess))
    meter=scene.objects[ROOT_ID]
    rtd=[]
    for name,(x,z) in PAIRS.items():
        back,depth=hit((x,FACE-.004,z),(0,1,0),meter)
        rim=[hit((x+dx,FACE-.004,z),(0,1,0),meter) for dx in (-.003,.003)]
        length=depth-max(d for _,d in rim)
        opened=(back==ROOT_ID+'__housing' and all(obj==ROOT_ID+'__'+name for obj,_ in rim)
                and abs(length-DEPTH)<1e-5)
        rtd.append(dict(terminal=name,bore_axis_open=opened,bore_depth_m=length))
    polarizer=check_polarizer(hit, scene.objects[POLARIZER])
    lids=check_lids(scene.objects, graph)
    ambient=check_ambient(scene.objects,graph,hit)
    weather=check_logger(hit,scene.objects[LOGGER])
    heaters=check_heaters(scene.objects)
    storage=check_storage(scene.objects)
    coating=check_station(scene.objects)
    calibration=check_calibration(scene.objects)
    carrier=check_carrier(scene.objects)
    witnesses=check_witnesses(scene.objects)
    stock=check_stock(scene.objects)
    integratir=check_integratir(scene.objects)
    nominal=all(abs(row['diameter_m']-2*RADIUS)<1e-6 and abs(row['thickness_m']-THICKNESS)<1e-6
                and all(abs(d-LEAD)<1e-6 for d in row['lead_lengths_m']) for row in heaters)
    passed=(nominal and all(s['supported_geometry'] for s in storage)
            and integratir['supported_geometry']
            and all(s['supported_geometry'] for s in stock)
            and all(w['supported_geometry'] for w in witnesses)
            and carrier['supported_geometry']
            and calibration['supported_geometry'] and calibration['terminal_fit']
            and all(s['supported_geometry'] for s in coating)
            and weather['primary_open'] and weather['secondary_open']
            and all(p['keyed_open'] for p in weather['ports'])
            and ambient['supported'] and all(row['supported'] for row in lids)
            and polarizer['aperture_axis_open'] and shell_open
            and all(p['bore_axis_open'] for p in rtd)
            and all(c['wire_entry_axis_open'] and c['driver_slot_recess_m']>.0004 for c in checks))
    result=dict(native_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),
                usb_shell_open=shell_open,terminal_checks=checks,rtd_terminal_checks=rtd,
                polarizer_check=polarizer,metal_lid_checks=lids,ambient_probe_check=ambient,
                weather_logger_check=weather,heater_checks=heaters,pe_storage_checks=storage,
                coating_checks=coating,calibration_check=calibration,carrier_check=carrier,
                witness_checks=witnesses,stock_checks=stock,integratir_check=integratir,passed=passed,
                scope='Static dimensions and opening checks. Heater fit is reported separately. No electrical qualification.')
    (BUILD/'geometry/interaction_checks.json').write_text(json.dumps(result,indent=2)+'\n')
    if not passed:
        raise ValueError('Interface geometry failed. See geometry/interaction_checks.json.')


def export():
    native=BUILD/'geometry/cooling_pilot.blend'
    if Path(bpy.data.filepath).resolve()!=native or bpy.data.is_dirty:
        raise ValueError('Open the saved native scene before checking the interaction geometry')
    check_interfaces(native)
    bpy.ops.object.select_all(action='DESELECT')
    curves=[o for o in bpy.context.scene.objects if o.parent and o.type in ('CURVE','FONT')]
    if curves:
        for o in curves:o.select_set(True)
        bpy.context.view_layer.objects.active=curves[0]
        bpy.ops.object.convert(target='MESH')
    bpy.ops.object.select_all(action='DESELECT')
    for o in bpy.context.scene.objects:
        if o.get('part_id') and o.parent:
            o.select_set(True);o.parent.select_set(True)
    path=BUILD/'geometry/cooling_pilot.glb'
    bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',use_selection=True,export_extras=True,export_apply=True)
    print('GLB_COMPACTION',compact(path))

if __name__=='__main__':
    bpy.ops.wm.open_mainfile(filepath=str(BUILD/'geometry/cooling_pilot.blend'))
    export()
