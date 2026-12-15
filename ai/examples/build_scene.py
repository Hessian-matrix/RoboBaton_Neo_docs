"""Blender background only: build editable objects from a reviewed, metre-based JSON plan."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def linear(v):
    srgb = v / 255
    return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4


def build(plan, dest):
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Run in a fresh background Blender, without an input .blend')
    data = json.loads(plan.read_text(encoding='utf8'))
    if data['units'] != 'm' or not data['objects']:
        raise ValueError('Supply a non-empty Z-up plan with sizes in metres')
    dest.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.name = 'RoboBaton Neo'
    materials = {}
    for name, color in data['palette'].items():
        rgb = bytes.fromhex(color.lstrip('#'))
        if len(rgb) != 3:
            raise ValueError('Use #rrggbb colors')
        material = bpy.data.materials.new(name)
        rgba = (*map(linear, rgb), 1.0)
        material.diffuse_color = rgba
        if bpy.app.version < (5, 0, 0):
            material.use_nodes = True
        shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value = rgba
        materials[name] = material
    seen = set()
    for spec in data['objects']:
        name = spec['name']
        if not name or name in seen or not spec['evidence']:
            raise ValueError('Use distinct object names with evidence or explicit inference')
        seen.add(name)
        center = spec['center']
        size = spec['size']
        if len(size) != 3 or len(center) != 3 or min(size) <= 0 or not all(map(math.isfinite, size + center)):
            raise ValueError('Expected three finite dimensions and coordinates')
        rotation = (0, 0, math.radians(spec.get('yaw_deg', 0)))
        shape = spec.get('shape', 'box')
        if shape == 'box':
            bpy.ops.mesh.primitive_cube_add(size=1, location=center, rotation=rotation)
        elif shape == 'cylinder':
            bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=.5, depth=1, location=center, rotation=rotation)
        else:
            raise ValueError(f'Unsupported primitive: {shape}')
        obj = bpy.context.object
        obj.name = name
        obj.scale = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.data.materials.append(materials[spec['material']])
        obj['evidence'] = spec['evidence']
        bevel = obj.modifiers.new('Edge radius', 'BEVEL')
        bevel.width = min(.009, min(size) / 12)
        bevel.segments = 3
    bpy.context.view_layer.update()
    corners = [obj.matrix_world @ Vector(p) for obj in scene.objects for p in obj.bound_box]
    low, high = [Vector(fn(axis) for axis in zip(*corners)) for fn in (min, max)]
    center, span = (low + high) / 2, (high - low).length
    bpy.ops.object.camera_add(location=center + Vector((1.1, -1.4, 1.0))*span)
    camera = scene.camera = bpy.context.object
    camera.rotation_euler = (center - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera.data.clip_end = max(100, span*5)
    bpy.ops.object.light_add(type='SUN', rotation=(.45, -.49, -.42))
    bpy.context.object.data.energy = 2.2
    scene.world = bpy.data.worlds.new('Daylight')
    scene.world.color = (.38, .44, .49)
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(dest/'scene.blend'), compress=True):
        raise RuntimeError('Blender save failed')
    if 'FINISHED' not in bpy.ops.export_scene.gltf(filepath=str(dest/'scene.glb'), export_format='GLB',
                                                  export_apply=True, export_cameras=True, export_extras=False):
        raise RuntimeError('GLB export failed')


if __name__ == '__main__':
    plan, dest = sys.argv[sys.argv.index('--')+1:]
    build(Path(plan).resolve(), Path(dest).resolve())
