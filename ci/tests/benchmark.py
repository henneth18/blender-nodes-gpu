# SPDX-License-Identifier: GPL-3.0-or-later
"""Đo tốc độ CPU và GPU bằng add-on có sẵn trong bản đóng gói, in kết quả ra màn hình.

blender --background --python benchmark.py [-- FULL]
"""
import sys

import bpy
import gpu

gpu.init()
bpy.ops.preferences.addon_enable(module="gpu_nodes_helper")
from gpu_nodes_helper import benchmark

size = 'FULL' if "FULL" in sys.argv else 'QUICK'
print(benchmark.as_text(benchmark.run(bpy.context, size)), flush=True)
