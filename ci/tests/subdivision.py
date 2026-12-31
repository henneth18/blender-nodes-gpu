# SPDX-License-Identifier: GPL-3.0-or-later
"""So kết quả chia nhỏ mesh trên CPU với Blender gốc, kể cả khi kết quả được lấy lại từ bộ nhớ đệm.

blender_goc --background --factory-startup --python subdivision.py -- record ket_qua.npz
blender     --background --factory-startup --python-exit-code 1 --python subdivision.py -- compare ket_qua.npz
"""
import sys
import time

import bpy
import numpy as np

mode, path = sys.argv[sys.argv.index("--") + 1:][:2]
rng = np.random.default_rng(5)
recorded = {}
expected = np.load(path) if mode == "compare" else None
failed = []
steps = 0

PROPERTIES = {'FLOAT_VECTOR': ("vector", 3), 'FLOAT2': ("vector", 2), 'FLOAT_COLOR': ("color", 4),
              'BYTE_COLOR': ("color", 4), 'INT32_2D': ("value", 2), 'INT16_2D': ("value", 2)}


def read_mesh(mesh):
    result = {}
    for attribute in mesh.attributes:
        name, components = PROPERTIES.get(attribute.data_type, ("value", 1))
        dtype = {'BOOLEAN': bool, 'INT': np.int32, 'INT8': np.int32, 'INT32_2D': np.int32,
                 'INT16_2D': np.int32}.get(attribute.data_type, np.float32)
        values = np.empty(len(attribute.data) * components, dtype)
        attribute.data.foreach_get(name, values)
        result["%s %s %s" % (attribute.domain, attribute.data_type, attribute.name)] = values
    normals = np.empty(len(mesh.loops) * 3, np.float32)
    mesh.corner_normals.foreach_get("vector", normals)
    result["normals"] = normals
    result["weights"] = np.array([g.weight for v in mesh.vertices[:2000] for g in v.groups], np.float32)
    names = [m.name if m else "-" for m in mesh.materials] + [mesh.color_attributes.active_color_name]
    names += [uv.name for uv in mesh.uv_layers if uv.active] + [uv.name for uv in mesh.uv_layers if uv.active_render]
    result["names"] = np.frombuffer(" ".join(names).encode(), np.uint8)
    return result


def step(name, obj):
    """Tính ba lần: lần hai được lưu lại, lần ba lấy từ bộ nhớ đệm."""
    global steps
    steps += 1
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for i in range(3):
        obj.update_tag()
        depsgraph.update()
        evaluated = obj.evaluated_get(depsgraph)
        result = read_mesh(evaluated.to_mesh())
        evaluated.to_mesh_clear()
        for key, values in result.items():
            key = name + "|" + key
            if mode == "record":
                recorded[key] = values
                continue
            other = expected[key] if key in expected.files else np.empty(0)
            same = values.shape == other.shape
            if same and values.dtype == np.float32:
                same = np.allclose(values, other, rtol=0, atol=2e-5, equal_nan=True)
            elif same:
                same = np.array_equal(values, other)
            if not same:
                failed.append(key)
                print("FAIL", key, "evaluation", i + 1, flush=True)


def node_group(idname, level, settings, crease):
    tree = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
    for in_out in ('INPUT', 'OUTPUT'):
        tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
    node = tree.nodes.new(idname)
    node.name = "Subdivide"
    node.inputs["Level"].default_value = level
    for name, value in settings.items():
        node.inputs[name].default_value = value
    if crease:
        attribute = tree.nodes.new("GeometryNodeInputNamedAttribute")
        attribute.inputs["Name"].default_value = "edge_value"
        tree.links.new(next(s for s in attribute.outputs if s.enabled), node.inputs["Edge Crease"])
    offset = tree.nodes.new("GeometryNodeSetPosition")
    offset.name = "Offset"
    tree.links.new(tree.nodes.new("NodeGroupInput").outputs[0], node.inputs[0])
    tree.links.new(node.outputs[0], offset.inputs[0])
    tree.links.new(offset.outputs[0], tree.nodes.new("NodeGroupOutput").inputs[0])
    return tree


def add_object(kind):
    if kind == "monkey":
        bpy.ops.mesh.primitive_monkey_add()
    else:
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=16, y_subdivisions=16)
    obj = bpy.context.object
    mesh = obj.data
    if kind == "monkey":
        # Thêm đỉnh và cạnh rời.
        mesh.vertices.add(3)
        for i in range(1, 4):
            mesh.vertices[-i].co = (3, i, 0)
        mesh.edges.add(1)
        mesh.edges[-1].vertices = (len(mesh.vertices) - 1, len(mesh.vertices) - 2)
        mesh.update()
    for name, domain, size in (("point_value", 'POINT', len(mesh.vertices)), ("edge_value", 'EDGE', len(mesh.edges)),
                               ("face_value", 'FACE', len(mesh.polygons)), ("corner_value", 'CORNER', len(mesh.loops))):
        mesh.attributes.new(name, 'FLOAT', domain).data.foreach_set("value", rng.random(size).astype(np.float32))
    mesh.uv_layers.new(name="Second")
    for group_i, name in enumerate(("Group", "Other")):
        group = obj.vertex_groups.new(name=name)
        for i in range(0, len(mesh.vertices), 2 + group_i):
            group.add([i], float(rng.random()), 'REPLACE')
    for name in "AB":
        mesh.materials.append(bpy.data.materials.new(kind + name))
    mesh.polygons.foreach_set("material_index", np.arange(len(mesh.polygons), dtype=np.int32) % 2)
    return obj


def test_nodes(kind):
    obj = add_object(kind)
    mesh = obj.data
    for idname, level, settings, crease in (
            ("GeometryNodeSubdivisionSurface", 3, {}, False),
            ("GeometryNodeSubdivisionSurface", 3, {}, True),
            ("GeometryNodeSubdivisionSurface", 3, {"Limit Surface": False}, False),
            ("GeometryNodeSubdivideMesh", 3, {}, False)):
        tree = node_group(idname, level, settings, crease)
        modifier = obj.modifiers.new("Nodes", 'NODES')
        modifier.node_group = tree
        name = "%s %s %s %s " % (kind, idname, settings, crease)
        step(name + "start", obj)
        tree.nodes["Offset"].inputs["Offset"].default_value = (0.1, 0.0, 0.0)
        step(name + "offset", obj)
        mesh.vertices[3].co.x += 0.1
        mesh.update()
        step(name + "vertex", obj)
        mesh.uv_layers[0].uv[5].vector.x += 0.2
        mesh.update()
        step(name + "uv", obj)
        obj.vertex_groups[0].add([4], 0.77, 'REPLACE')
        step(name + "weight", obj)
        mesh.materials[0] = bpy.data.materials.new("New")
        step(name + "material", obj)
        mesh.uv_layers.active_index = 1
        step(name + "active uv", obj)
        mesh.uv_layers.active_index = 0
        mesh.attributes["point_value"].name = "renamed"
        step(name + "rename", obj)
        mesh.attributes["renamed"].name = "point_value"
        tree.nodes["Subdivide"].inputs["Level"].default_value = level + 1
        step(name + "level", obj)
        obj.modifiers.remove(modifier)
    bpy.data.objects.remove(obj)


def test_modifier(kind):
    obj = add_object(kind)
    mesh = obj.data
    modifier = obj.modifiers.new("Subdivision", 'SUBSURF')
    modifier.levels = 3
    name = kind + " modifier "
    step(name + "last", obj)
    displace = obj.modifiers.new("Displace", 'DISPLACE')
    displace.strength = 0.1
    step(name + "not last", obj)
    displace.strength = 0.3
    step(name + "strength", obj)
    modifier.show_only_control_edges = False
    step(name + "all edges", obj)
    modifier.boundary_smooth = 'PRESERVE_CORNERS'
    step(name + "boundary", obj)
    modifier.uv_smooth = 'SMOOTH_ALL'
    step(name + "uv smooth", obj)
    crease = mesh.attributes.new("crease_edge", 'FLOAT', 'EDGE')
    crease.data.foreach_set("value", (rng.random(len(mesh.edges)) * 0.8).astype(np.float32))
    mesh.update()
    step(name + "crease", obj)
    mesh.normals_split_custom_set([(0.0, 0.6, 0.8)] * len(mesh.loops))
    step(name + "normals", obj)
    modifier.use_custom_normals = True
    step(name + "custom normals", obj)
    bpy.data.objects.remove(obj)


def test_speed():
    """Khi chỉ phần phía sau thay đổi thì không phải chia nhỏ lại."""
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=100, y_subdivisions=100)
    obj = bpy.context.object
    tree = node_group("GeometryNodeSubdivisionSurface", 3, {}, False)
    obj.modifiers.new("Nodes", 'NODES').node_group = tree
    depsgraph = bpy.context.evaluated_depsgraph_get()
    times = []
    for i in range(8):
        tree.nodes["Offset"].inputs["Offset"].default_value = (0.0, 0.0, 0.1 * i)
        start = time.perf_counter()
        depsgraph.update()
        times.append((time.perf_counter() - start) * 1000)
    print("milliseconds per evaluation:", " ".join("%.1f" % t for t in times), flush=True)
    if mode == "compare" and min(times[3:]) > times[0] * 0.5:
        failed.append("speed")


for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
bpy.context.preferences.system.use_gpu_subdivision = False
for kind in ("monkey", "grid"):
    test_nodes(kind)
    test_modifier(kind)
test_speed()
if mode == "record":
    np.savez(path, **recorded)
    print("RECORDED", len(recorded), "arrays in", steps, "steps", flush=True)
else:
    print("RESULT", "FAILED" if failed else "OK", len(expected.files), "arrays in", steps, "steps", flush=True)
sys.exit(1 if failed else 0)
