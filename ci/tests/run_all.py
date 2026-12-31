# SPDX-License-Identifier: GPL-3.0-or-later
"""Chạy mọi bài so kết quả tính trên CPU và trên GPU, không cần mở cửa sổ.

blender --background --factory-startup --python-exit-code 1 --python run_all.py [-- --gpu-backend vulkan]
"""
import os
import subprocess
import sys
import time

import bpy

folder = os.path.dirname(os.path.abspath(__file__))
extra = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []

# Mỗi bài chạy trong một tiến trình riêng để không dồn bộ nhớ.
TESTS = (
    ("compare_nodes.py", "--moderate", "FunctionNode", "Switch", "Conversion"),
    ("compare_nodes.py", "--moderate", "ShaderNode", "--exclude", "Tex"),
    ("compare_nodes.py", "--moderate", "Tex", "--exclude", "Voronoi"),
    ("compare_nodes.py", "--moderate", "Voronoi"),
    ("compare_sampling.py",),
    ("compare_geometry.py",),
    ("compare_assets.py",),
)


def crash_report(lines):
    """Phần đầu của báo cáo khi Blender bị tắt đột ngột: lỗi gì và ở hàm nào."""
    starts = [i for i, line in enumerate(lines) if line.startswith(("Error   :", "# backtrace", "Exception Record"))]
    if not starts:
        return []
    report = lines[starts[0]:starts[0] + 70]
    ends = [i for i, line in enumerate(report) if line.startswith(("Threads:", "Loaded Modules"))]
    return report[:ends[0]] if ends else report


print("Blender", bpy.app.version_string, bpy.app.build_hash.decode(), "|", bpy.app.build_platform.decode(), *extra, flush=True)
failed = []
for name, *arguments in TESTS:
    print("=====", name, *arguments, flush=True)
    start = time.time()
    result = subprocess.run(
        [bpy.app.binary_path, "--background", "--factory-startup", "--console-crash-handler",
         "--python-exit-code", "1", *extra,
         "--python", os.path.join(folder, name), "--", *arguments],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines = result.stdout.splitlines()
    useful = [line for line in lines if line.startswith(("GPU", "TOTAL", "FAIL", "WRONG", "ERR", "conversions")) or
              "max error" in line or "max difference" in line or "rror" in line]
    print("\n".join(line[:300] for line in useful[-150:]))
    if result.returncode != 0:
        failed.append(" ".join((name, *arguments)))
        print("exit code", result.returncode)
        print("\n".join(line[:300] for line in crash_report(lines) or lines[-25:]))
    print("%.0f s" % (time.time() - start), flush=True)
print("RESULT FAILED: " + ", ".join(failed) if failed else "RESULT OK", flush=True)
sys.exit(1 if failed else 0)
