# SPDX-License-Identifier: GPL-3.0-or-later
"""Tìm lý do vì sao Subdivision của một object chưa chạy trên GPU."""

import bpy

# Chỉ dời vị trí điểm, không đổi cấu trúc mesh.
DEFORM_MODIFIERS = {
    'ARMATURE', 'CAST', 'CORRECTIVE_SMOOTH', 'CURVE', 'DISPLACE', 'HOOK', 'LAPLACIANDEFORM', 'LAPLACIANSMOOTH',
    'LATTICE', 'MESH_DEFORM', 'SHRINKWRAP', 'SIMPLE_DEFORM', 'SMOOTH', 'SURFACE_DEFORM', 'WARP', 'WAVE',
}


def enabled_modifiers(obj):
    return [m for m in obj.modifiers if m.show_viewport]


def analyze(obj, depsgraph=None):
    """Trả về None nếu object không có Subdivision, ngược lại là dict mô tả tình trạng."""
    if obj.type != 'MESH':
        return None
    modifiers = enabled_modifiers(obj)
    subsurfs = [m for m in modifiers if m.type == 'SUBSURF']
    if not subsurfs:
        return None
    last = subsurfs[-1]
    result = {"object": obj.name, "modifier": last.name, "gpu": False, "reasons": [], "following": [],
              "can_move": False}
    if not bpy.context.preferences.system.use_gpu_subdivision:
        result["reasons"].append("GPU Subdivision đang tắt trong Preferences")
    index = modifiers.index(last)
    following = modifiers[index + 1:]
    if following:
        result["following"] = [m.name for m in following]
        result["can_move"] = all(m.type in DEFORM_MODIFIERS for m in following)
        result["reasons"].append("Còn modifier nằm sau: " + ", ".join(m.name for m in following))
    levels = last.levels
    if levels == 0:
        result["reasons"].append("Levels Viewport bằng 0")
    # Pháp tuyến tách ở góc mặt chặn GPU. Dùng mesh đã tính vì modifier phía trước cũng có thể tạo ra nó.
    mesh = obj.evaluated_get(depsgraph).data if depsgraph else obj.data
    if getattr(mesh, "normals_domain", 'POINT') == 'CORNER':
        result["reasons"].append("Mesh có cạnh Sharp hoặc Custom Normals")
    result["gpu"] = not result["reasons"]
    return result


def move_to_end(obj, modifier_name):
    """Đưa modifier xuống cuối. Trả về True nếu vị trí thay đổi."""
    index = obj.modifiers.find(modifier_name)
    last = len(obj.modifiers) - 1
    if index in (-1, last):
        return False
    obj.modifiers.move(index, last)
    return True
