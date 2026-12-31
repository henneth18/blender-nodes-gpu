# SPDX-License-Identifier: GPL-3.0-or-later
"""Kéo vật bằng chuột giả lập và kiểm tra lựa chọn "Dừng khi đang kéo" của cây Geometry Nodes.

blender --factory-startup --enable-event-simulate --python ci/tests/pause_while_moving.py

In "RESULT OK" hoặc "RESULT FAILED" rồi tự thoát.
"""
import os
import traceback

import bpy
import numpy as np

PROPERTY = "pause_geometry_nodes_while_moving"
failed = []


def check(ok, *text):
    print("ok  " if ok else "FAIL", *text, flush=True)
    if not ok:
        failed.append(text)


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return window, area, region


def follow_group(target):
    """Mọi điểm dời theo vị trí của object target."""
    tree = bpy.data.node_groups.new("Follow", 'GeometryNodeTree')
    for in_out in ('INPUT', 'OUTPUT'):
        tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
    info = tree.nodes.new("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value = target
    position = tree.nodes.new("GeometryNodeSetPosition")
    tree.links.new(tree.nodes.new("NodeGroupInput").outputs[0], position.inputs["Geometry"])
    tree.links.new(info.outputs["Location"], position.inputs["Offset"])
    tree.links.new(position.outputs[0], tree.nodes.new("NodeGroupOutput").inputs[0])
    return tree


def center(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.data
    positions = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", positions)
    return positions.reshape(-1, 3).mean(axis=0)


def is_close(a, b):
    return bool(np.allclose(np.array(a), np.array(b), atol=1e-4))


def steps():
    window, area, region = view3d()
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 3))
    plant = bpy.context.object
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    mover = bpy.context.object
    plant.modifiers.new("Nodes", 'NODES').node_group = follow_group(mover)
    x, y = region.x + region.width // 2, region.y + region.height // 2
    yield
    # Phím đầu tiên chỉ đóng màn hình chào.
    window.event_simulate('MOUSEMOVE', 'NOTHING', x=x, y=y)
    window.event_simulate('ESC', 'PRESS', x=x, y=y)
    window.event_simulate('ESC', 'RELEASE', x=x, y=y)
    yield
    yield

    def select(obj):
        for other in bpy.context.view_layer.objects:
            other.select_set(other == obj)
        bpy.context.view_layer.objects.active = obj

    def drag(end_type):
        """Phím G, dời chuột ba lần, rồi thả hoặc huỷ. Trả về (vị trí vật, tâm cây) sau mỗi lần dời."""
        window.event_simulate('MOUSEMOVE', 'NOTHING', x=x, y=y)
        yield
        window.event_simulate('G', 'PRESS', x=x, y=y)
        window.event_simulate('G', 'RELEASE', x=x, y=y)
        yield
        for i in range(1, 4):
            window.event_simulate('MOUSEMOVE', 'NOTHING', x=x + 40 * i, y=y + 10 * i)
            yield
            yield
            history.append((np.array(mover.location), center(plant)))
        window.event_simulate(end_type, 'PRESS', x=x + 120, y=y + 30)
        window.event_simulate(end_type, 'RELEASE', x=x + 120, y=y + 30)
        yield
        yield

    history = []
    for is_paused in (False, True, False):
        plant[PROPERTY] = is_paused
        plant.update_tag()
        yield
        for end_type in ('LEFTMOUSE', 'ESC'):
            label = "%s, %s:" % ("paused" if is_paused else "not paused", end_type)
            select(mover)
            start = np.array(mover.location)
            offset = center(plant) - start
            history.clear()
            yield from drag(end_type)
            moved = [not is_close(location, start) for location, _ in history]
            check(all(moved), label, "the object moves while dragging", [h[0].round(2).tolist() for h in history])
            if is_paused:
                check(all(is_close(c, start + offset) for _, c in history), label, "nodes wait while dragging")
            else:
                check(all(is_close(c, location + offset) for location, c in history), label, "nodes follow while dragging")
            check(is_close(center(plant), np.array(mover.location) + offset), label, "nodes are correct afterwards")
            check(is_close(mover.location, start) == (end_type == 'ESC'), label, "the object stays where it was released")

    # Kéo các điểm của chính object đó trong Edit Mode.
    plant[PROPERTY] = True
    plant.update_tag()
    select(plant)
    yield
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
    yield
    yield from drag('LEFTMOUSE')
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.object.mode_set(mode='OBJECT')
    yield
    average = np.mean([v.co[:] for v in plant.data.vertices], axis=0)
    check(not is_close(average, (0, 0, 0)), "edit mode: the points moved", average.round(2).tolist())
    check(is_close(center(plant), average + np.array(mover.location)), "edit mode: nodes are correct afterwards")

    # Shift+D: vật mới được tạo ra rồi kéo ngay.
    select(mover)
    yield
    window.event_simulate('MOUSEMOVE', 'NOTHING', x=x, y=y)
    window.event_simulate('D', 'PRESS', x=x, y=y, shift=True)
    window.event_simulate('D', 'RELEASE', x=x, y=y, shift=True)
    yield
    window.event_simulate('MOUSEMOVE', 'NOTHING', x=x + 50, y=y)
    yield
    window.event_simulate('LEFTMOUSE', 'PRESS', x=x + 50, y=y)
    window.event_simulate('LEFTMOUSE', 'RELEASE', x=x + 50, y=y)
    yield
    yield
    check(len(bpy.data.objects) == 3, "duplicate and move")
    check(is_close(center(plant), average + np.array(mover.location)), "duplicate and move: nodes are correct")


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
