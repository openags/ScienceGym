"""Export all authored parts, including Blender curves and lettering, to GLB."""
import bpy
import hashlib
import json
import sys
from pathlib import Path
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
from interaction_geometry import BUILD, PIN_SIGNALS
from compact_glb import compact


def check_interfaces(native):
    """Cast against all visible, evaluated surfaces of the saved assembly."""
    scene=bpy.context.scene
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    usb=scene.objects['MCC_USB_TC']

    def hit(pos,axis):
        pt=usb.matrix_world @ Vector(pos)
        direction=usb.matrix_world.to_3x3() @ Vector(axis)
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
    passed=shell_open and all(c['wire_entry_axis_open'] and c['driver_slot_recess_m']>.0004
                              for c in checks)
    result=dict(native_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),
                usb_shell_open=shell_open,terminal_checks=checks,passed=passed,
                scope='Static axis and lip rays in estimated geometry. No tool fit or electrical qualification.')
    (BUILD/'geometry/interaction_checks.json').write_text(json.dumps(result,indent=2)+'\n')
    if not passed:
        raise ValueError('USB or terminal cavity check failed. See geometry/interaction_checks.json.')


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
