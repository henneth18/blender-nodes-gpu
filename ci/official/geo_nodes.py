# SPDX-License-Identifier: GPL-3.0-or-later
"""Chạy các bài kiểm thử chính thức của Blender cho Geometry Nodes, chọn được thiết bị.

blender --background --factory-startup --python geo_nodes.py -- <source Blender> <ORIGINAL | CPU | GPU> <thư mục>
"""
import contextlib
import io
import json
import os
import sys
import traceback

import bpy
import gpu

source, device, folder = sys.argv[sys.argv.index("--") + 1:][:3]
sys.path.append(os.path.join(source, "tests", "python"))
from modules.mesh_test import BlendFileTest, GeoNodesSimulationTest

gpu.init()
path = os.path.join(source, "tests", "files", "modeling", "geometry_nodes", *folder.split("/"))
passed = failed = used_gpu = 0
for name in sorted(os.listdir(path)):
    if not name.endswith(".blend"):
        continue
    file = os.path.join(path, name)
    if os.path.getsize(file) < 1000:
        print("MISSING", folder, name, flush=True)
        continue
    print("RUN", folder, name, flush=True)
    output = io.StringIO()
    stats = None
    try:
        with contextlib.redirect_stdout(output):
            bpy.ops.wm.open_mainfile(filepath=file, load_ui=False)
            # Mặc định cần ít nhất 256 phần tử, còn các file này thường có rất ít.
            bpy.app.debug_value = 5206
            system = bpy.context.preferences.system
            if device != "ORIGINAL":
                system.geometry_nodes_device = device
                system.geometry_nodes_gpu_statistics_reset()
            if folder == "simulation":
                test = GeoNodesSimulationTest("test_object", "expected_object", threshold=1e-4, frames_num=5)
            else:
                test = BlendFileTest("test_object", "expected_object", threshold=1e-4)
            success = test.run_test()
            if device != "ORIGINAL":
                stats = json.loads(system.geometry_nodes_gpu_statistics)
    except Exception:
        success = False
        output.write(traceback.format_exc())
    on_gpu = stats["gpu"]["evaluations"] if stats else 0
    used_gpu += on_gpu > 0
    passed += bool(success)
    failed += not success
    print("PASS" if success else "FAIL", device, folder, name, "gpu", on_gpu, "cpu", stats and stats["cpu"]["evaluations"],
          "failures", stats and stats["failures"], (stats and stats["unsupported_functions"]) or "", flush=True)
    if not success:
        text = output.getvalue().strip().splitlines()
        print("\n".join("      " + line[:300] for line in text[-14:]), flush=True)
print("FOLDER", device, folder, "passed", passed, "failed", failed, "used GPU", used_gpu, flush=True)
