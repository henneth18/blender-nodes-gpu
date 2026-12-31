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
from gpu_nodes_helper import benchmark, node_support

print("Cycles:", gpu_nodes_helper.gpu_settings.available_cycles_backend())
devices = [info["device"] for info in node_support.table().values()]
print("node:", {name: devices.count(name) for name in ("GPU", "CPU", "NONE")})
assert len(devices) == 360

benchmark.SIZES['QUICK'] = (100_000,)
results = benchmark.run(bpy.context, 'QUICK')
print(benchmark.as_text(results))
assert all(on_gpu is not None for _name, _points, _on_cpu, on_gpu in results), "GPU không chạy được"
print("ADD-ON OK", flush=True)
