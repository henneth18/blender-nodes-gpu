# SPDX-License-Identifier: GPL-3.0-or-later
"""Mở cửa sổ Blender thật và so hình vẽ khi node Subdivision Surface được chia nhỏ trên CPU và trên GPU.

blender --factory-startup --python ci/tests/viewport_subdivision.py

In "RESULT OK" hoặc "RESULT FAILED" rồi tự thoát.
"""
import os
import traceback

import bpy
import gpu
import numpy as np

SIZE = (640, 480)
system = bpy.context.preferences.system
failed = []


def check(ok, *text):
    print("ok  " if ok else "FAIL", *text, flush=True)
    if not ok:
        failed.append(text)


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return window, area, region, area.spaces.active


def draw():
    window, area, region, space = view3d()
    offscreen = gpu.types.GPUOffScreen(*SIZE)
    view = space.region_3d
    with bpy.context.temp_override(window=window, area=area, region=region):
        offscreen.draw_view3d(bpy.context.scene, bpy.context.view_layer, space, region, view.view_matrix,
                              view.window_matrix, do_color_management=True)
    with offscreen.bind():
        buffer = gpu.state.active_framebuffer_get().read_color(0, 0, *SIZE, 4, 0, 'UBYTE')
    buffer.dimensions = SIZE[0] * SIZE[1] * 4
    pixels = np.array(buffer, dtype=np.uint8).reshape(SIZE[1], SIZE[0], 4)[..., :3].astype(int)
    offscreen.free()
    return pixels


def subdivision_group(level, displace):
    tree = bpy.data.node_groups.new("Subdivision", 'GeometryNodeTree')
    for in_out in ('INPUT', 'OUTPUT'):
        tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
    socket = tree.nodes.new("NodeGroupInput").outputs[0]
    if displace:
        noise = tree.nodes.new("ShaderNodeTexNoise")
        position = tree.nodes.new("GeometryNodeSetPosition")
        tree.links.new(socket, position.inputs["Geometry"])
        tree.links.new(noise.outputs["Color"], position.inputs["Offset"])
        socket = position.outputs[0]
    node = tree.nodes.new("GeometryNodeSubdivisionSurface")
    node.inputs["Level"].default_value = level
    tree.links.new(socket, node.inputs[0])
    tree.links.new(node.outputs[0], tree.nodes.new("NodeGroupOutput").inputs[0])
    return tree


def evaluated_positions(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    positions = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", positions)
    evaluated.to_mesh_clear()
    return positions


def steps():
    print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get(), flush=True)
    window, area, region, space = view3d()
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_monkey_add()
    obj = bpy.context.object
    modifier = obj.modifiers.new("Nodes", 'NODES')
    space.shading.type = 'SOLID'
    space.overlay.show_floor = False
    space.region_3d.view_distance = 4.0
    space.region_3d.view_location = (0, 0, 0)
    yield
    for smooth in (False, True):
        for polygon in obj.data.polygons:
            polygon.use_smooth = smooth
        for displace, level in ((False, 1), (False, 3), (True, 3)):
            modifier.node_group = subdivision_group(level, displace)
            images = []
            positions = []
            for on_gpu in (False, True):
                system.use_gpu_subdivision = on_gpu
                obj.data.update()
                obj.update_tag()
                yield
                images.append(draw())
                positions.append(evaluated_positions(obj))
            different = float((np.abs(images[0] - images[1]).max(-1) > 16).mean())
            label = "smooth %s, displace %s, level %d" % (smooth, displace, level)
            check(images[0].std() > 1.0 and different < 0.004, label, "pixels that differ: %.3f%%" % (different * 100))
            check(positions[0].shape == positions[1].shape and np.allclose(positions[0], positions[1], atol=1e-5),
                  label, "vertices:", len(positions[1]) // 3)
    for mode in ('EDIT', 'SCULPT', 'VERTEX_PAINT', 'OBJECT'):
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.object.mode_set(mode=mode)
        yield
        draw()
        print("mode", mode, flush=True)


generator = steps()


def tick():
    try:
        next(generator)
        return 0.05
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
        failed.append("error")
    print("RESULT", "FAILED" if failed else "OK", flush=True)
    if failed:
        os._exit(1)
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(tick, first_interval=1.0)
