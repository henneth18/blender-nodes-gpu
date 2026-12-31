# SPDX-License-Identifier: GPL-3.0-or-later
"""Đọc, bật và khôi phục các thiết lập GPU của Blender. Không phụ thuộc vào giao diện."""

import bpy

# Thứ tự ưu tiên: OptiX nhanh nhất trên RTX, sau đó tới CUDA, rồi các hãng khác.
CYCLES_BACKENDS = ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI")


def has_node_gpu_support():
    """True nếu đây là bản Blender đã vá (tính node trên GPU)."""
    return "geometry_nodes_device" in bpy.types.PreferencesSystem.bl_rna.properties


def cycles_preferences():
    addon = bpy.context.preferences.addons.get("cycles")
    return addon.preferences if addon else None


def available_cycles_backend():
    """Trả về (tên backend, [tên GPU]) tốt nhất mà máy này có, hoặc (None, [])."""
    prefs = cycles_preferences()
    if prefs is None:
        return None, []
    for backend in CYCLES_BACKENDS:
        try:
            devices = prefs.get_devices_for_type(backend)
        except (ValueError, TypeError, AttributeError):
            continue
        names = [d.name for d in devices or [] if d.type != 'CPU']
        if names:
            return backend, names
    return None, []


def _set(owner, name, value, changes, label):
    """Đổi một thuộc tính và ghi lại giá trị cũ. Bỏ qua nếu bản Blender này không có."""
    if owner is None or name not in owner.bl_rna.properties:
        return
    old = getattr(owner, name)
    if old == value:
        return
    try:
        setattr(owner, name, value)
    except (TypeError, AttributeError):
        return
    changes.append((label, name, old, value))


def enable_all(scenes, node_device='AUTO'):
    """Bật mọi tùy chọn GPU. Trả về danh sách (nơi thay đổi, thuộc tính, giá trị cũ, giá trị mới)."""
    changes = []
    system = bpy.context.preferences.system
    _set(system, "use_gpu_subdivision", True, changes, "preferences")
    _set(system, "geometry_nodes_device", node_device, changes, "preferences")

    prefs = cycles_preferences()
    backend, _names = available_cycles_backend()
    if prefs is not None and backend is not None:
        _set(prefs, "compute_device_type", backend, changes, "cycles")
        prefs.get_devices_for_type(backend)
        for device in prefs.devices:
            if device.type == backend:
                _set(device, "use", True, changes, "cycles_device:" + device.id)

    for scene in scenes:
        label = "scene:" + scene.name
        render = scene.render
        _set(render, "compositor_device", 'GPU', changes, label)
        _set(render, "compositor_denoise_device", 'AUTO', changes, label)
        if backend is not None and hasattr(scene, "cycles"):
            for name, value in (("device", 'GPU'),
                                ("denoising_use_gpu", True),
                                ("preview_denoising_use_gpu", True)):
                _set(scene.cycles, name, value, changes, label + ":cycles")
    return changes


def restore(changes):
    """Đưa các thuộc tính về giá trị cũ. Trả về số thuộc tính đã khôi phục."""
    count = 0
    system = bpy.context.preferences.system
    prefs = cycles_preferences()
    for label, name, old, _new in reversed(changes):
        owner = None
        if label == "preferences":
            owner = system
        elif label == "cycles":
            owner = prefs
        elif label.startswith("cycles_device:") and prefs is not None:
            device_id = label.split(":", 1)[1]
            owner = next((d for d in prefs.devices if d.id == device_id), None)
        elif label.startswith("scene:"):
            scene_name = label[len("scene:"):]
            is_cycles = scene_name.endswith(":cycles")
            scene = bpy.data.scenes.get(scene_name[:-len(":cycles")] if is_cycles else scene_name)
            if scene is not None:
                owner = scene.cycles if is_cycles else scene.render
        if owner is None:
            continue
        try:
            setattr(owner, name, old)
            count += 1
        except (TypeError, AttributeError):
            pass
    return count


def status(scene):
    """Tình trạng hiện tại: danh sách (tên, đang dùng GPU hay không, ghi chú)."""
    system = bpy.context.preferences.system
    result = []
    if has_node_gpu_support():
        device = system.geometry_nodes_device
        note = {'AUTO': "Tự động", 'GPU': "Luôn GPU", 'CPU': "Chỉ CPU"}[device]
        result.append(("Geometry Nodes", device != 'CPU', note))
    else:
        result.append(("Geometry Nodes", False, "Cần bản đã vá"))
    result.append(("Subdivision", system.use_gpu_subdivision, ""))

    render = scene.render
    if "compositor_device" in render.bl_rna.properties:
        result.append(("Compositor", render.compositor_device == 'GPU', ""))
    if hasattr(scene, "cycles"):
        backend, names = available_cycles_backend()
        prefs = cycles_preferences()
        uses_gpu = scene.cycles.device == 'GPU' and prefs is not None and \
            prefs.compute_device_type != 'NONE'
        note = ", ".join(sorted(set(names))) if names else "Không tìm thấy GPU cho Cycles"
        result.append(("Cycles", uses_gpu and backend is not None, note))
        result.append(("Khử nhiễu", bool(getattr(scene.cycles, "denoising_use_gpu", False)), ""))
    return result
