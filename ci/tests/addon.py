# SPDX-License-Identifier: GPL-3.0-or-later
"""Bật add-on có sẵn trong bản đóng gói và thử các chức năng chính."""
import json

import bpy
import gpu

gpu.init()
system = bpy.context.preferences.system
print("Blender", bpy.app.version_string, "|", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get())
print("scripts:", bpy.utils.user_resource('SCRIPTS'))
assert bpy.ops.preferences.addon_enable(module="gpu_nodes_helper") == {'FINISHED'}
assert bpy.ops.gpu_helper.enable() == {'FINISHED'}
assert system.geometry_nodes_device == 'AUTO' and system.use_gpu_subdivision

import gpu_nodes_helper
from gpu_nodes_helper import benchmark, node_support, slow_nodes

print("Cycles:", gpu_nodes_helper.gpu_settings.available_cycles_backend())
devices = [info["device"] for info in node_support.table().values()]
print("node:", {name: devices.count(name) for name in ("GPU", "CPU", "NONE")})
assert len(devices) == 360

# Tìm cây node chậm và bật "Dừng khi đang kéo" cho nó.
tree = bpy.data.node_groups.new("Slow", 'GeometryNodeTree')
for in_out in ('INPUT', 'OUTPUT'):
    tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
subdivide = tree.nodes.new("GeometryNodeSubdivideMesh")
subdivide.inputs["Level"].default_value = 9
tree.links.new(tree.nodes.new("NodeGroupInput").outputs[0], subdivide.inputs[0])
tree.links.new(subdivide.outputs[0], tree.nodes.new("NodeGroupOutput").inputs[0])
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object
cube.modifiers.new("Slow", 'NODES').node_group = tree
bpy.context.view_layer.update()
assert slow_nodes.is_supported(system)
found = slow_nodes.find(bpy.context.view_layer)
print("cây node chậm:", [(obj.name, round(seconds, 2)) for obj, seconds in found])
assert [obj for obj, _seconds in found] == [cube]
assert not slow_nodes.is_pause_enabled(cube)
assert bpy.ops.gpu_helper.toggle_pause(object_name=cube.name) == {'FINISHED'}
assert slow_nodes.is_pause_enabled(cube) and cube["pause_geometry_nodes_while_moving"] is True
assert bpy.ops.gpu_helper.toggle_pause(object_name=cube.name) == {'FINISHED'}
assert not slow_nodes.is_pause_enabled(cube)
bpy.data.objects.remove(cube)

benchmark.SIZES['QUICK'] = (100_000,)
results = benchmark.run(bpy.context, 'QUICK')
print(benchmark.as_text(results))
assert all(on_gpu is not None for _name, _points, _on_cpu, on_gpu in results), "GPU không chạy được"
print("ADD-ON OK", flush=True)
