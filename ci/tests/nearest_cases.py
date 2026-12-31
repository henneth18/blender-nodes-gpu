# SPDX-License-Identifier: GPL-3.0-or-later
"""Tìm điểm gần nhất trên nhiều hình khác nhau (kể cả hình hỏng) rồi lưu kết quả, để so bản đã vá với bản gốc.

blender --background --factory-startup --python nearest_cases.py -- --out ket-qua.npz
blender --background --factory-startup --python nearest_cases.py -- --compare a.npz b.npz
"""
import sys

import numpy as np

# Các điểm lấy mẫu có toạ độ không hợp lệ hoặc quá xa.
INVALID_SAMPLES = slice(12, 17)

arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]

if arguments[0] == "--compare":
    def load(path):
        arrays = dict(np.load(path))
        for name, values in arrays.items():
            if name.endswith(" position"):
                # Không tìm thấy gì thì Blender gốc trả về vùng nhớ chưa ghi, không so được.
                values[INVALID_SAMPLES] = 0.0
        return arrays

    a, b = (load(path) for path in arguments[1:3])
    names = sorted(set(a) | set(b))
    different = [name for name in names if name not in a or name not in b or a[name].tobytes() != b[name].tobytes()]
    for name in different[:40]:
        if name in a and name in b:
            rows = np.flatnonzero((np.atleast_2d(a[name].T) != np.atleast_2d(b[name].T)).any(axis=0))
            print("DIFFERENT", name, "rows", len(rows), rows[:4], a[name][rows[:2]].tolist(), b[name][rows[:2]].tolist())
    print("arrays: %d, values: %d, different arrays: %d" % (len(names), sum(v.size for v in a.values()), len(different)))
    print("RESULT", "FAILED" if different else "OK", flush=True)
    sys.exit(1 if different else 0)

import bpy

SAMPLES = 1500
rng = np.random.default_rng(7)


def shape(kind, count):
    """Trả về các đỉnh; cứ 3 đỉnh là một tam giác, cứ 2 đỉnh là một cạnh."""
    if kind == "random":
        return rng.uniform(-1, 1, (count, 3))
    if kind == "grid":
        return np.round(rng.uniform(-3, 3, (count, 3))) / 3
    if kind == "line":
        t = np.arange(count) * 0.01
        return np.stack((t, np.sin(t), np.zeros(count)), axis=1)
    if kind == "same":
        return np.tile(rng.uniform(-1, 1, (1, 3)), (count, 1))
    if kind == "far":
        return rng.uniform(-1, 1, (count, 3)) + (5000, -3000, 100)
    if kind == "tiny":
        return rng.uniform(-1, 1, (count, 3)) * 1e-5
    if kind == "small faces":
        base = np.repeat(rng.uniform(-1, 1, (count // 6 + 1, 3)), 6, axis=0)[:count]
        return base + rng.uniform(-0.02, 0.02, (count, 3))
    if kind == "thin faces":
        base = np.repeat(rng.uniform(-1, 1, (count // 6 + 1, 3)), 6, axis=0)[:count]
        return base + rng.uniform(-1, 1, (count, 3)) * (0.3, 1e-6, 1e-7)
    if kind == "infinite":
        points = rng.uniform(-1, 1, (count, 3))
        points[count // 2] = (np.inf, 0, 0)
        return points
    raise ValueError(kind)


def make_mesh(name, points):
    mesh = bpy.data.meshes.new(name)
    count = len(points)
    faces = np.arange(count // 3 * 3).reshape(-1, 3)
    edges = np.arange(count // 2 * 2).reshape(-1, 2)
    mesh.from_pydata(points.tolist(), edges.tolist(), faces.tolist())
    return mesh


def sample_positions(points):
    finite = points[np.isfinite(points).all(axis=1)]
    low, high = finite.min(axis=0), finite.max(axis=0)
    size = np.maximum(high - low, 1e-6)
    parts = SAMPLES // 5
    samples = np.concatenate((
        rng.uniform(low - size * 0.2, high + size * 0.2, (parts, 3)),
        finite[rng.integers(0, len(finite), parts)],
        finite[rng.integers(0, len(finite), parts)] + rng.normal(0, 0.01, (parts, 3)) * size,
        (finite[rng.integers(0, len(finite), parts)] + finite[rng.integers(0, len(finite), parts)]) / 2,
        np.cumsum(rng.normal(0, 0.002, (parts, 3)), axis=0) * size + (low + high) / 2,
    ))
    samples[10] = high + size * 1000
    samples[11] = low - size * 1e6
    samples[12] = 1e30
    samples[13] = np.nan
    samples[14, 1] = np.nan
    samples[15] = np.inf
    samples[16, 2] = -np.inf
    samples[17] = -0.0
    return samples


def make_group(target):
    tree = bpy.data.node_groups.new("Nearest", 'GeometryNodeTree')
    for in_out in ('INPUT', 'OUTPUT'):
        tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
    info = tree.nodes.new("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value = target
    to_points = tree.nodes.new("GeometryNodeMeshToPoints")
    tree.links.new(info.outputs["Geometry"], to_points.inputs[0])
    socket = tree.nodes.new("NodeGroupInput").outputs[0]
    names = []

    def store(name, data_type, value):
        nonlocal socket
        node = tree.nodes.new("GeometryNodeStoreNamedAttribute")
        node.data_type = data_type
        node.domain = 'POINT'
        node.inputs["Name"].default_value = name
        tree.links.new(socket, node.inputs["Geometry"])
        tree.links.new(value, next(s for s in node.inputs if s.name == "Value" and s.enabled))
        socket = node.outputs[0]
        names.append((name, data_type))

    for source_name, source in (("mesh", info.outputs["Geometry"]), ("cloud", to_points.outputs[0])):
        for element in ('POINTS', 'EDGES', 'FACES') if source_name == "mesh" else ('POINTS',):
            node = tree.nodes.new("GeometryNodeProximity")
            node.target_element = element
            tree.links.new(source, node.inputs[0])
            label = "%s %s " % (source_name, element.lower())
            store(label + "position", 'FLOAT_VECTOR', node.outputs["Position"])
            store(label + "distance", 'FLOAT', node.outputs["Distance"])
            store(label + "valid", 'BOOLEAN', node.outputs["Is Valid"])
        for domain in ('POINT', 'EDGE', 'FACE', 'CORNER') if source_name == "mesh" else ('POINT',):
            node = tree.nodes.new("GeometryNodeSampleNearest")
            node.domain = domain
            tree.links.new(source, node.inputs[0])
            store("%s nearest %s" % (source_name, domain.lower()), 'INT', node.outputs[0])
    node = tree.nodes.new("GeometryNodeSampleNearestSurface")
    node.data_type = 'FLOAT_VECTOR'
    tree.links.new(info.outputs["Geometry"], node.inputs[0])
    position = tree.nodes.new("GeometryNodeInputPosition")
    tree.links.new(position.outputs[0], next(s for s in node.inputs if s.name == "Value" and s.enabled))
    store("surface value", 'FLOAT_VECTOR', next(s for s in node.outputs if s.name == "Value" and s.enabled))
    store("surface valid", 'BOOLEAN', node.outputs["Is Valid"])
    tree.links.new(socket, tree.nodes.new("NodeGroupOutput").inputs[0])
    return tree, names


def main():
    if hasattr(bpy.context.preferences.system, "geometry_nodes_device"):
        bpy.context.preferences.system.geometry_nodes_device = 'CPU'
    target = bpy.data.objects.new("Target", bpy.data.meshes.new("Target"))
    sampler = bpy.data.objects.new("Sampler", bpy.data.meshes.new("Sampler"))
    for obj in (target, sampler):
        bpy.context.scene.collection.objects.link(obj)
    tree, names = make_group(target)
    sampler.modifiers.new("Nodes", 'NODES').node_group = tree
    result = {}
    sizes = [*range(1, 70), 96, 127, 128, 129, 200, 255, 256, 257, 500, 777, 1023, 1024, 1025, 3000, 6000, 30000, 90000]
    for kind in ("random", "grid", "line", "same", "far", "tiny", "small faces", "thin faces", "infinite"):
        for count in sizes if kind in {"random", "small faces"} else sizes[::7] + [6000]:
            points = shape(kind, count).astype(np.float32)
            if not np.isfinite(points).all(axis=1).any():
                continue
            samples = sample_positions(points.astype(np.float64)).astype(np.float32)
            for obj, mesh in ((target, make_mesh("Target", points)), (sampler, make_mesh("Sampler", samples[:0]))):
                old = obj.data
                obj.data = mesh
                bpy.data.meshes.remove(old)
            sampler.data.vertices.add(len(samples))
            sampler.data.vertices.foreach_set("co", samples.ravel())
            sampler.data.update()
            mesh = sampler.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
            for name, data_type in names:
                attribute = mesh.attributes[name]
                size, dtype, prop = {'FLOAT': (1, np.float32, "value"), 'INT': (1, np.int32, "value"), 'BOOLEAN': (1, bool, "value"),
                                     'FLOAT_VECTOR': (3, np.float32, "vector")}[data_type]
                values = np.empty(len(samples) * size, dtype)
                attribute.data.foreach_get(prop, values)
                result["%s %d | %s" % (kind, count, name)] = values.reshape(-1, size) if size > 1 else values
    path = arguments[arguments.index("--out") + 1]
    np.savez_compressed(path, **result)
    print("SAVED", len(result), "arrays", flush=True)


main()
