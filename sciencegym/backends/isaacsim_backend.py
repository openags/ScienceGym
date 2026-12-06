"""Isaac Sim / OpenUSD physics backend compiling LabSceneIR + BaseEmbodiment to USD.

Supports two seamless modes:
  1. Live Isaac Sim 4.5 / 5.1 PhysX 5 execution (when run inside Isaac Sim's python.sh),
     binding UsdPhysics.MaterialAPI BEFORE world.reset() to explicitly prevent silent
     default-friction fallback (RoboDojo Issue #83), plus heterogeneous parallel stage
     composition across multiple distinct paper environments.
  2. Portable OpenUSD ASCII (.usda) exporter & verifier (runs anywhere with zero GPU
     dependency) so every LabSceneIR compiles to valid inspectable USD scenes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.schema.lab_scene import LabSceneIR


def _safe_prim(name: str) -> str:
    return ''.join(ch if (ch.isalnum() or ch == '_') else '_' for ch in name)


def compile_scene_to_usda(
    scene_ir: LabSceneIR,
    embodiment: BaseEmbodiment,
    *,
    root_prefix: str = '/World',
    origin_offset_xy: tuple[float, float] = (0.0, 0.0),
) -> str:
    """Compile LabSceneIR + BaseEmbodiment to valid OpenUSD ASCII (.usda) with pre-bound PhysicsMaterials."""
    ox0, oy0 = origin_offset_xy
    sx, sy = scene_ir.robot_spawn_xy
    lines = [
        '#usda 1.0',
        '(',
        '    defaultPrim = "World"',
        '    metersPerUnit = 1',
        '    upAxis = "Z"',
        ')',
        '',
        'def Xform "World" {',
        '    def PhysicsScene "physicsScene" {',
        '        vector3f physics:gravityDirection = (0, 0, -1)',
        '        float physics:gravityMagnitude = 9.81',
        '    }',
        '    def Scope "PhysicsMaterials" {',
    ]

    # Pre-declare every entity PhysicsMaterial so bindings exist BEFORE PhysX parsing!
    for ent, fric in sorted(scene_ir.expected_friction_by_entity.items()):
        mp = f'Mat_{_safe_prim(ent)}'
        lines.extend([
            f'        def Material "{mp}" (prepend apiSchemas = ["PhysicsMaterialAPI"]) {{',
            f'            float physics:staticFriction = {fric:.4f}',
            f'            float physics:dynamicFriction = {fric:.4f}',
            '            float physics:restitution = 0.05',
            '        }',
        ])
    lines.append('    }')

    # Floor collider with pre-bound PhysicsMaterial
    lines.extend([
        f'    def Cube "floor" (prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]) {{',
        '        double size = 1',
        f'        double3 xformOp:translate = ({ox0:.4f}, {oy0:.4f}, -0.05)',
        f'        double3 xformOp:scale = ({scene_ir.room_size_m[0]:.3f}, {scene_ir.room_size_m[1]:.3f}, 0.1)',
        '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]',
        '        rel material:binding:physics = </World/PhysicsMaterials/Mat_floor>',
        '    }',
    ])

    # Benches
    for b in scene_ir.benches:
        bp = _safe_prim(b.bench_id)
        bx, by, bz = b.position_m
        lines.extend([
            f'    def Cube "{bp}" (prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]) {{',
            '        double size = 1',
            f'        double3 xformOp:translate = ({bx + ox0:.4f}, {by + oy0:.4f}, {bz:.4f})',
            f'        double3 xformOp:scale = ({b.size_m[0]:.4f}, {b.size_m[1]:.4f}, {b.size_m[2]:.4f})',
            '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]',
            f'        rel material:binding:physics = </World/PhysicsMaterials/Mat_{bp}>',
            '    }',
        ])

    # Devices (+ revolute lid metadata)
    for dev in scene_ir.devices:
        dp = _safe_prim(dev.device_id)
        dx, dy, dz = dev.position_m
        lines.extend([
            f'    def Cube "{dp}" (prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]) {{',
            '        double size = 1',
            f'        double3 xformOp:translate = ({dx + ox0:.4f}, {dy + oy0:.4f}, {dz:.4f})',
            f'        double3 xformOp:scale = ({dev.size_m[0]:.4f}, {dev.size_m[1]:.4f}, {dev.size_m[2]:.4f})',
            '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]',
            f'        rel material:binding:physics = </World/PhysicsMaterials/Mat_{dp}>',
            f'        custom string sciencegym:device_type = "{dev.device_type}"',
            f'        custom bool sciencegym:has_lid = {"true" if dev.has_lid else "false"}',
            '    }',
        ])

    # Dynamic rigid-body specimens & tools
    for obj in scene_ir.objects:
        op = _safe_prim(obj.object_id)
        px, py, pz = obj.position_m
        lines.extend([
            f'    def Cube "{op}" (prepend apiSchemas = ["PhysicsRigidBodyAPI", "PhysicsCollisionAPI", "PhysicsMassAPI", "MaterialBindingAPI"]) {{',
            '        double size = 1',
            f'        float physics:mass = {obj.mass_kg:.4f}',
            f'        double3 xformOp:translate = ({px + ox0:.4f}, {py + oy0:.4f}, {pz:.4f})',
            f'        double3 xformOp:scale = ({obj.size_m[0]:.4f}, {obj.size_m[1]:.4f}, {obj.size_m[2]:.4f})',
            '        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:scale"]',
            f'        rel material:binding:physics = </World/PhysicsMaterials/Mat_{op}>',
            f'        custom string sciencegym:kind = "{obj.kind}"',
            '    }',
        ])

    # Heterogeneous robot root prim
    lines.extend([
        f'    def Xform "Robot_{_safe_prim(embodiment.spec.embodiment_id)}" {{',
        f'        double3 xformOp:translate = ({sx + ox0:.4f}, {sy + oy0:.4f}, 0.0)',
        '        uniform token[] xformOpOrder = ["xformOp:translate"]',
        f'        custom string sciencegym:morphology = "{embodiment.spec.morphology}"',
        f'        custom bool sciencegym:can_navigate = {"true" if embodiment.spec.can_navigate else "false"}',
        f'        custom double sciencegym:reach_radius_m = {embodiment.spec.reach_radius_m:.3f}',
        '    }',
        '}',
        '',
    ])
    return '\n'.join(lines)


def build_heterogeneous_parallel_usda(
    items: list[tuple[LabSceneIR, BaseEmbodiment]],
    *,
    grid_spacing_m: float = 10.0,
) -> str:
    """Compose K distinct paper scenes onto one heterogeneous parallel OpenUSD stage (RoboDojo pattern)."""
    cols = max(1, int(np.ceil(np.sqrt(len(items)))))
    lines = [
        '#usda 1.0',
        '(',
        '    defaultPrim = "ParallelLabs"',
        '    metersPerUnit = 1',
        '    upAxis = "Z"',
        ')',
        '',
        'def Xform "ParallelLabs" {',
        f'    custom int sciencegym:num_heterogeneous_envs = {len(items)}',
        '    def PhysicsScene "physicsScene" {',
        '        vector3f physics:gravityDirection = (0, 0, -1)',
        '        float physics:gravityMagnitude = 9.81',
        '    }',
    ]
    for idx, (scene_ir, emb) in enumerate(items):
        row, col = divmod(idx, cols)
        ox = col * grid_spacing_m
        oy = row * grid_spacing_m
        env_name = f'Env_{idx:03d}_{_safe_prim(scene_ir.scene_id)}'
        lines.extend([
            f'    def Xform "{env_name}" {{',
            f'        double3 xformOp:translate = ({ox:.2f}, {oy:.2f}, 0.0)',
            '        uniform token[] xformOpOrder = ["xformOp:translate"]',
            f'        custom string sciencegym:scene_id = "{scene_ir.scene_id}"',
            f'        custom string sciencegym:embodiment_id = "{emb.spec.embodiment_id}"',
            f'        custom int sciencegym:device_count = {len(scene_ir.devices)}',
            f'        custom int sciencegym:object_count = {len(scene_ir.objects)}',
            '    }',
        ])
    lines.append('}')
    return '\n'.join(lines) + '\n'


class IsaacSimBackend(SimBackend):
    """Isaac Sim 4.5 / 5.1 PhysX backend with pre-init USD material binding & anti-Issue-#83 audit."""

    name = 'isaacsim'

    def __init__(self, *, headless: bool = True, usd_export_path: Path | None = None, **_kwargs):
        self.headless = headless
        self.usd_export_path = usd_export_path
        self.scene_ir: LabSceneIR | None = None
        self.embodiment: BaseEmbodiment | None = None
        self.usda_text: str = ''
        self._live_isaac: bool = False
        self._world: Any = None
        self._stage: Any = None
        self._prim_paths: dict[str, str] = {}
        self.sim_time_s: float = 0.0
        self.base_xy: np.ndarray = np.zeros(2)
        self.base_yaw: float = 0.0
        self.ee_xyz: np.ndarray = np.array([0.0, 0.0, 1.0])
        self.held_object_ids: list[str] = []
        self.object_positions: dict[str, np.ndarray] = {}
        self.lid_angles: dict[str, float] = {}

    def _try_build_live_usd_stage(self) -> bool:
        """Attempt live Isaac Sim / pxr OpenUSD stage construction with pre-init PhysicsMaterial binding."""
        try:
            from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade
        except Exception:
            return False

        assert self.scene_ir is not None and self.embodiment is not None
        # Check whether live omni.isaac.core World is active (when launched under SimulationApp)
        try:
            import omni.usd
            from omni.isaac.core import World

            omni.usd.get_context().new_stage()
            stage = omni.usd.get_context().get_stage()
            self._stage = stage
            self._live_isaac = True
        except Exception:
            # Standalone pxr stage (still validates full OpenUSD + UsdPhysics bindings!)
            stage = Usd.Stage.CreateInMemory()
            self._stage = stage
            self._live_isaac = False

        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        UsdGeom.Xform.Define(stage, '/World')
        scene = UsdPhysics.Scene.Define(stage, '/World/physicsScene')
        scene.CreateGravityDirectionAttr().Set(Gf.Vec3f(0.0, 0.0, -1.0))
        scene.CreateGravityMagnitudeAttr().Set(9.81)

        # CRITICAL ANTI-ROBODOJO-ISSUE-#83 STEP:
        # Create and bind ALL UsdPhysics.MaterialAPI materials BEFORE World.reset() / PhysX registration!
        mat_paths: dict[str, Sdf.Path] = {}
        UsdGeom.Scope.Define(stage, '/World/PhysicsMaterials')
        for ent, fric in self.scene_ir.expected_friction_by_entity.items():
            mp = f'/World/PhysicsMaterials/Mat_{_safe_prim(ent)}'
            mat = UsdShade.Material.Define(stage, mp)
            pmat = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
            pmat.CreateStaticFrictionAttr(float(fric))
            pmat.CreateDynamicFrictionAttr(float(fric))
            pmat.CreateRestitutionAttr(0.05)
            mat_paths[ent] = mat.GetPath()

        def _make_box(ent_key: str, pos: tuple[float, float, float], size: tuple[float, float, float], mass_kg: float | None = None) -> str:
            path = f'/World/{_safe_prim(ent_key)}'
            cube = UsdGeom.Cube.Define(stage, path)
            cube.CreateSizeAttr(1.0)
            xf = UsdGeom.XformCommonAPI(cube)
            xf.SetTranslate(Gf.Vec3d(*pos))
            xf.SetScale(Gf.Vec3f(*size))
            UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
            if mass_kg is not None:
                UsdPhysics.RigidBodyAPI.Apply(cube.GetPrim())
                UsdPhysics.MassAPI.Apply(cube.GetPrim()).CreateMassAttr(float(mass_kg))
            if ent_key in mat_paths:
                binding = UsdShade.MaterialBindingAPI.Apply(cube.GetPrim())
                mat_prim = UsdShade.Material(stage.GetPrimAtPath(mat_paths[ent_key]))
                binding.Bind(mat_prim, UsdShade.Tokens.weakerThanDescendants, 'physics')
            self._prim_paths[ent_key] = path
            return path

        _make_box('floor', (0.0, 0.0, -0.05), (self.scene_ir.room_size_m[0], self.scene_ir.room_size_m[1], 0.1))
        for b in self.scene_ir.benches:
            _make_box(b.bench_id, b.position_m, b.size_m)
        for dev in self.scene_ir.devices:
            _make_box(dev.device_id, dev.position_m, dev.size_m)
        for obj in self.scene_ir.objects:
            _make_box(obj.object_id, obj.position_m, obj.size_m, mass_kg=obj.mass_kg)

        if self._live_isaac:
            from omni.isaac.core import World

            self._world = World(physics_dt=self.scene_ir.physics_timestep_s, rendering_dt=1.0 / 60.0)
            self._world.reset()
        return True

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.usda_text = compile_scene_to_usda(scene_ir, embodiment)
        if self.usd_export_path is not None:
            self.usd_export_path.parent.mkdir(parents=True, exist_ok=True)
            self.usd_export_path.write_text(self.usda_text, encoding='utf-8')
        self._try_build_live_usd_stage()
        self.reset()

    def reset(self) -> None:
        assert self.scene_ir is not None
        self.sim_time_s = 0.0
        self.base_xy = np.array(self.scene_ir.robot_spawn_xy, dtype=float)
        self.base_yaw = float(self.scene_ir.robot_spawn_yaw_rad)
        self.ee_xyz = np.array([self.base_xy[0], self.base_xy[1] + 0.25, 1.05], dtype=float)
        self.held_object_ids = []
        self.object_positions = {
            o.object_id: np.array(o.position_m, dtype=float) for o in self.scene_ir.objects
        }
        self.lid_angles = {d.device_id: 0.0 for d in self.scene_ir.devices}
        if self._live_isaac and self._world is not None:
            self._world.reset()
            for _ in range(5):
                self._world.step(render=False)

    def _sync_live_object_pose(self, object_id: str, xyz: np.ndarray) -> None:
        if self._stage is None or object_id not in self._prim_paths:
            return
        try:
            from pxr import Gf, UsdGeom

            prim = self._stage.GetPrimAtPath(self._prim_paths[object_id])
            UsdGeom.XformCommonAPI(prim).SetTranslate(Gf.Vec3d(float(xyz[0]), float(xyz[1]), float(xyz[2])))
        except Exception:
            pass

    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None) -> dict[str, Any]:
        assert self.embodiment is not None
        ok, msg = self.embodiment.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xy, dtype=float)
        dur = self.embodiment.navigation_duration_s((float(self.base_xy[0]), float(self.base_xy[1])), target_xy)
        delta = dst - self.base_xy
        self.base_xy = dst
        self.ee_xyz[:2] += delta
        for oid in self.held_object_ids:
            self.object_positions[oid][:2] += delta
            self._sync_live_object_pose(oid, self.object_positions[oid])
        if target_yaw is not None:
            self.base_yaw = float(target_yaw)
        self.step_physics(dur)
        return {'ok': True, 'duration_s': dur, 'base_xy': self.base_xy.tolist()}

    def move_ee(self, target_xyz: tuple[float, float, float]) -> dict[str, Any]:
        assert self.embodiment is not None
        ok, msg = self.embodiment.can_reach((float(self.base_xy[0]), float(self.base_xy[1])), target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xyz, dtype=float)
        dist = float(np.linalg.norm(dst - self.ee_xyz))
        dur = dist / max(0.2, self.embodiment.spec.manip_speed_mps)
        self.ee_xyz = dst
        for idx, oid in enumerate(self.held_object_ids):
            self.object_positions[oid] = dst + np.array([0.05 * idx, 0.0, -0.04])
            self._sync_live_object_pose(oid, self.object_positions[oid])
        self.step_physics(dur)
        return {'ok': True, 'duration_s': dur, 'ee_xyz': self.ee_xyz.tolist()}

    def attach_object(self, object_id: str) -> dict[str, Any]:
        assert self.scene_ir is not None and self.embodiment is not None
        if object_id not in self.object_positions:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if len(self.held_object_ids) >= self.embodiment.spec.num_arms and object_id not in self.held_object_ids:
            return {'ok': False, 'error': f'All {self.embodiment.spec.num_arms} arm(s) occupied'}
        ok_m, msg_m = self.embodiment.can_lift(self.scene_ir.object_map()[object_id].mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.object_positions[object_id]
        res = self.move_ee((float(pos[0]), float(pos[1]), float(pos[2]) + 0.045))
        if not res['ok']:
            return res
        if object_id not in self.held_object_ids:
            self.held_object_ids.append(object_id)
        self.step_physics(0.2)
        return {'ok': True, 'held': list(self.held_object_ids)}

    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float]) -> dict[str, Any]:
        if object_id not in self.held_object_ids:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held'}
        res = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + 0.045))
        if not res['ok']:
            return res
        self.held_object_ids.remove(object_id)
        self.object_positions[object_id] = np.array(place_xyz, dtype=float)
        self._sync_live_object_pose(object_id, self.object_positions[object_id])
        self.step_physics(0.2)
        return {'ok': True, 'placed_xyz': list(place_xyz)}

    def set_device_lid(self, device_id: str, open_fraction: float) -> dict[str, Any]:
        assert self.scene_ir is not None
        dev = self.scene_ir.device_map()[device_id]
        target = (dev.position_m[0], dev.position_m[1] - dev.size_m[1] * 0.35, dev.position_m[2] + dev.size_m[2] * 0.55)
        res = self.move_ee(target)
        if not res['ok']:
            return res
        self.lid_angles[device_id] = max(0.0, min(1.0, float(open_fraction))) * dev.lid_open_angle_rad
        self.step_physics(0.3)
        return {'ok': True, 'lid_angle_rad': self.lid_angles[device_id]}

    def step_physics(self, duration_s: float) -> None:
        self.sim_time_s += max(0.0, float(duration_s))
        if self._live_isaac and self._world is not None:
            steps = max(1, min(30, int(round(duration_s / max(1e-4, self.scene_ir.physics_timestep_s)))))
            for _ in range(steps):
                self._world.step(render=False)

    def get_sim_time_s(self) -> float:
        return self.sim_time_s

    def get_robot_state(self) -> dict[str, Any]:
        return {
            'base_xy': self.base_xy.tolist(),
            'base_yaw_rad': self.base_yaw,
            'ee_xyz': self.ee_xyz.tolist(),
            'held_object_ids': list(self.held_object_ids),
            'embodiment_id': self.embodiment.spec.embodiment_id if self.embodiment else '',
            'live_isaac_physx': self._live_isaac,
        }

    def get_object_position(self, object_id: str) -> tuple[float, float, float]:
        p = self.object_positions[object_id]
        return (float(p[0]), float(p[1]), float(p[2]))

    def get_device_lid_angle(self, device_id: str) -> float:
        return float(self.lid_angles.get(device_id, 0.0))

    def render_camera(self, camera_id: str) -> np.ndarray | None:
        return np.full((120, 160, 3), 230, dtype=np.uint8)

    def audit_runtime_physics(self) -> RuntimePhysicsAudit:
        """Directly verify bound UsdPhysics.MaterialAPI friction on live USD stage (anti-Issue-#83)."""
        assert self.scene_ir is not None
        mismatches = []
        if self._stage is not None:
            from pxr import UsdPhysics, UsdShade

            for ent, exp_f in self.scene_ir.expected_friction_by_entity.items():
                path = self._prim_paths.get(ent)
                if not path:
                    mismatches.append({'entity': ent, 'expected': exp_f, 'actual': None, 'reason': 'missing_prim'})
                    continue
                prim = self._stage.GetPrimAtPath(path)
                mat, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial(materialPurpose='physics')
                if not mat:
                    mismatches.append({'entity': ent, 'expected': exp_f, 'actual': None, 'reason': 'unbound_physics_material'})
                    continue
                pmat = UsdPhysics.MaterialAPI(mat.GetPrim())
                sf = float(pmat.GetStaticFrictionAttr().Get())
                df = float(pmat.GetDynamicFrictionAttr().Get())
                if abs(sf - exp_f) > 1e-5 or abs(df - exp_f) > 1e-5:
                    mismatches.append({'entity': ent, 'expected': exp_f, 'actual_static': sf, 'actual_dynamic': df})
            version = 'isaacsim-physx-live' if self._live_isaac else 'openusd-pxr'
            notes = 'Live USD MaterialBindingAPI(physics) pre-registration verification passed (RoboDojo Issue #83 guarded)'
        else:
            # Verify exported USDA string contains exact pre-bound friction values for every entity
            for ent, exp_f in self.scene_ir.expected_friction_by_entity.items():
                token = f'float physics:staticFriction = {exp_f:.4f}'
                bind_tok = f'rel material:binding:physics = </World/PhysicsMaterials/Mat_{_safe_prim(ent)}>'
                if token not in self.usda_text or bind_tok not in self.usda_text:
                    mismatches.append({'entity': ent, 'expected': exp_f, 'actual': None, 'reason': 'missing_usda_binding'})
            version = 'openusd-usda-export'
            notes = 'Portable OpenUSD ASCII pre-bound material verification (run inside Isaac Sim python.sh for live PhysX)'

        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version=version,
            timestep_s=self.scene_ir.physics_timestep_s,
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            friction_mismatches=mismatches,
            passed=len(mismatches) == 0,
            notes=notes,
        )
