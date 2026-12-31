# SPDX-License-Identifier: GPL-3.0-or-later
"""Tìm cây Geometry Nodes chậm và dừng tính chúng trong lúc kéo vật."""

import json

# Bản Blender đã vá đọc thuộc tính này trước khi tính cây node.
PROPERTY = "pause_geometry_nodes_while_moving"
MIN_SECONDS = 0.1

_is_supported = None


def is_supported(system):
    global _is_supported
    if _is_supported is None:
        try:
            statistics = json.loads(system.geometry_nodes_gpu_statistics)
        except (AttributeError, ValueError):
            statistics = {}
        _is_supported = "pause_while_moving" in statistics.get("features", ())
    return _is_supported


def is_pause_enabled(obj):
    return bool(obj.get(PROPERTY, False))


def toggle_pause(obj):
    if obj.library or obj.override_library:
        return False
    obj[PROPERTY] = not is_pause_enabled(obj)
    # Tính lại một lần để có sẵn hình dùng trong lúc kéo.
    obj.update_tag()
    return True


def find(view_layer, limit=6):
    """Trả về các object có cây node chậm nhất và số giây của lần tính gần nhất."""
    depsgraph = view_layer.depsgraph
    if depsgraph is None:
        return []
    result = []
    for obj in view_layer.objects:
        names = [modifier.name for modifier in obj.modifiers if modifier.type == 'NODES']
        if not names:
            continue
        evaluated = obj.evaluated_get(depsgraph).modifiers
        seconds = sum(evaluated[name].execution_time for name in names if name in evaluated)
        if seconds >= MIN_SECONDS or is_pause_enabled(obj):
            result.append((obj, seconds))
    result.sort(key=lambda item: -item[1])
    # Xếp theo tên để các nút không đổi chỗ sau mỗi lần tính.
    return sorted(result[:limit], key=lambda item: item[0].name)
