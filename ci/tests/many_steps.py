# SPDX-License-Identifier: GPL-3.0-or-later
"""Cây node gồm hàng nghìn bước nhỏ nối tiếp nhau: so kết quả và thời gian của bản đã vá với bản gốc.

blender --background --factory-startup --python many_steps.py -- record ket-qua.npz
blender --background --factory-startup --python many_steps.py -- compare ket-qua.npz

GPU không giúp được kiểu cây này vì mỗi bước chỉ có vài trăm tới vài nghìn điểm và phải chờ bước trước.
"""
import sys
import time

import bpy
import numpy as np

arguments = sys.argv[sys.argv.index("--") + 1:]
mode, path = arguments[:2]
UPDATES = 5

rng = np.random.default_rng(3)


def add_object(name, vertices, faces=(), edges=()):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(np.asarray(vertices).tolist(), np.asarray(edges).tolist(), np.asarray(faces).tolist())
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def tubes(count, segments, sides=4, radius=0.006):
    """Nhiều ống mảnh uốn lượn."""
    t = np.linspace(0, 1, segments + 1)[None, :, None]
    start = rng.uniform(-1, 1, (count, 1, 3))
    phase = rng.uniform(0, 6.28, (count, 1, 3))
    direction = rng.normal(0, 1, (count, 1, 3))
    center = start + direction * t * 0.8 + np.sin(t * (6, 7, 9) + phase) * 0.12
    angle = np.arange(sides) / sides * 2 * np.pi
    ring = np.stack((np.cos(angle), np.sin(angle), np.cos(angle * 2) * 0.3), axis=-1) * radius
    vertices = (center[:, :, None, :] + ring).reshape(-1, 3)
    i = np.arange(count * (segments + 1) * sides).reshape(count, segments + 1, sides)
    a, b = i[:, :-1], i[:, 1:]
    faces = np.stack((a, np.roll(a, -1, axis=2), np.roll(b, -1, axis=2), b), axis=-1).reshape(-1, 4)
    return vertices.astype(np.float32), faces


class Builder:
    def __init__(self, name):
        self.tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
        for in_out in ('INPUT', 'OUTPUT'):
            self.tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
        self.input = self.node("NodeGroupInput").outputs[0]
        self.output = self.node("NodeGroupOutput").inputs[0]

    def node(self, kind, **properties):
        node = self.tree.nodes.new(kind)
        for name, value in properties.items():
            setattr(node, name, value)
        return node

    def link(self, value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def vector(self, operation, a, b=None, scale=None):
        node = self.node("ShaderNodeVectorMath", operation=operation)
        self.link(a, node.inputs[0])
        if b is not None:
            self.link(b, node.inputs[1])
        if scale is not None:
            self.link(scale, node.inputs["Scale"])
        return node.outputs["Vector"]

    def math(self, operation, a, b=0.0):
        node = self.node("ShaderNodeMath", operation=operation)
        self.link(a, node.inputs[0])
        self.link(b, node.inputs[1])
        return node.outputs[0]

    def position(self):
        return self.node("GeometryNodeInputPosition").outputs[0]

    def move(self, geometry, offset):
        node = self.node("GeometryNodeSetPosition")
        self.link(geometry, node.inputs["Geometry"])
        self.link(offset, node.inputs["Offset"])
        return node.outputs[0]

    def object_info(self, obj):
        node = self.node("GeometryNodeObjectInfo", transform_space='RELATIVE')
        node.inputs["Object"].default_value = obj
        return node

    def repeat(self, geometry, iterations):
        start, end = self.node("GeometryNodeRepeatInput"), self.node("GeometryNodeRepeatOutput")
        start.pair_with_output(end)
        start.inputs["Iterations"].default_value = iterations
        self.link(geometry, start.inputs["Geometry"])
        return start.outputs["Geometry"], start.outputs["Iteration"], end


def leaf_group(target, mover):
    """540 bước, mỗi bước tìm điểm gần nhất cho vài trăm điểm trên một hình 400 nghìn tam giác."""
    b = Builder("Leaf")
    # Hình thay đổi sau mỗi lần cập nhật nên cây tìm kiếm phải dựng lại.
    wave = b.vector('SCALE', b.vector('SINE', b.vector('ADD', b.position(), b.object_info(mover).outputs["Location"])), scale=0.001)
    target_geometry = b.move(b.object_info(target).outputs["Geometry"], wave)
    geometry, iteration, end = b.repeat(b.input, 540)
    near = b.node("GeometryNodeProximity", target_element='FACES')
    b.link(target_geometry, near.inputs[0])
    away = b.vector('SCALE', b.vector('SUBTRACT', b.position(), near.outputs["Position"]), scale=0.15)
    turn = b.node("ShaderNodeCombineXYZ")
    b.link(b.math('MULTIPLY', b.math('SINE', b.math('MULTIPLY', iteration, 0.7)), 0.01), turn.inputs[0])
    b.link(b.math('MULTIPLY', b.math('COSINE', b.math('MULTIPLY', iteration, 0.3)), 0.01), turn.inputs[1])
    geometry = b.move(geometry, b.vector('ADD', away, turn.outputs[0]))
    b.link(geometry, end.inputs["Geometry"])
    b.link(end.outputs["Geometry"], b.output)
    return b.tree


def grow_group(target, mover):
    """120 bước, mỗi bước có nhiều phép tính nhẹ nối tiếp, và tìm trong chính hình của bước trước."""
    b = Builder("Grow")
    mover_geometry = b.object_info(mover).outputs["Geometry"]
    geometry, iteration, end = b.repeat(b.input, 120)
    for k in range(3):
        value = b.vector('SCALE', b.position(), scale=1.7)
        for i in range(12):
            value = b.vector(('SINE', 'MULTIPLY', 'FRACTION')[i % 3], value, (1.3, 0.7, 1.1))
        value = b.vector('SCALE', b.vector('SUBTRACT', value, (0.5, 0.5, 0.5)), scale=0.02)
        for element, source in (('FACES', mover_geometry), ('EDGES', geometry)):
            near = b.node("GeometryNodeProximity", target_element=element)
            b.link(source, near.inputs[0])
            b.link(b.vector('ADD', b.position(), value), near.inputs["Source Position" if "Source Position" in near.inputs else "Sample Position"])
            value = b.vector('ADD', value, b.vector('SCALE', b.vector('SUBTRACT', near.outputs["Position"], b.position()), scale=0.02))
        nearest = b.node("GeometryNodeSampleNearest", domain='POINT')
        b.link(geometry, nearest.inputs[0])
        b.link(b.vector('ADD', b.position(), (0.05, 0.0, 0.0)), nearest.inputs["Sample Position"])
        value = b.vector('ADD', value, b.vector('SCALE', (0.0, 0.0, 0.001), scale=b.math('FRACT', b.math('MULTIPLY', nearest.outputs[0], 0.37))))
        geometry = b.move(geometry, value)
    b.link(geometry, end.inputs["Geometry"])
    b.link(end.outputs["Geometry"], b.output)
    return b.tree


def positions(obj):
    mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    values = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", values)
    return values


bpy.ops.wm.read_factory_settings(use_empty=True)
corners = [(x, y, z) for x in (-0.3, 0.3) for y in (-0.3, 0.3) for z in (-0.3, 0.3)]
mover = add_object("Mover", corners, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
thin_tubes = add_object("Tubes", *tubes(500, 100))
leaf_points = (rng.uniform(-1, 1, (20, 1, 3)) + rng.uniform(-0.05, 0.05, (1, 18, 3))).reshape(-1, 3)
leaves = add_object("Leaves", leaf_points)
strand = np.cumsum(rng.normal(0, 0.03, (1500, 3)), axis=0)
branch = add_object("Branch", strand, edges=np.stack((np.arange(1499), np.arange(1, 1500)), axis=1))
leaves.modifiers.new("Nodes", 'NODES').node_group = leaf_group(thin_tubes, mover)
branch.modifiers.new("Nodes", 'NODES').node_group = grow_group(thin_tubes, mover)

view_layer = bpy.context.view_layer
view_layer.update()
results, seconds = {}, []
for i in range(UPDATES):
    mover.location.x = 0.01 * (i + 1)
    start = time.perf_counter()
    view_layer.update()
    seconds.append(time.perf_counter() - start)
    for obj in (leaves, branch):
        results["%s %d" % (obj.name, i)] = positions(obj)
parts = {obj.name: obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).modifiers[0].execution_time for obj in (leaves, branch)}
print("%s: %.0f ms per update (%s)" % (
    mode, min(seconds) * 1000, ", ".join("%s %.0f ms" % (name, value * 1000) for name, value in parts.items())), flush=True)

if mode == "record":
    np.savez(path, seconds=min(seconds), **results)
else:
    expected = np.load(path)
    different = [name for name, values in results.items() if values.tobytes() != expected[name].tobytes()]
    print("different results:", different or "none")
    print("%.1f times as fast as the original" % (float(expected["seconds"]) / min(seconds)))
    print("RESULT", "FAILED" if different else "OK", flush=True)
    sys.exit(1 if different else 0)
