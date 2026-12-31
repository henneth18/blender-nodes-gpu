# SPDX-License-Identifier: GPL-3.0-or-later
"""Chế độ Automatic không được đổi qua lại giữa CPU và GPU, nếu không ảnh động sẽ bị nháy.

White Noise nhận giá trị vừa tính ra, nên chỉ cần lệch một bit là cho số ngẫu nhiên khác hẳn.

blender --background --factory-startup --python-exit-code 1 --python ci/tests/automatic_device.py
"""
import sys
import time

import bpy
import gpu
import numpy as np

gpu.init()
system = bpy.context.preferences.system
print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get())
scene = bpy.context.scene
failed = []


def check(ok, *text):
    print("ok  " if ok else "FAIL", *text, flush=True)
    if not ok:
        failed.append(text)


class Tree:
    def __init__(self):
        self.tree = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
        for in_out in ('INPUT', 'OUTPUT'):
            self.tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
        self.geometry = self.tree.nodes.new("NodeGroupInput").outputs[0]
        self.output = self.tree.nodes.new("NodeGroupOutput")
        self.tree.links.new(self.geometry, self.output.inputs[0])

    def node(self, idname, inputs=None, **settings):
        node = self.tree.nodes.new(idname)
        for name, value in settings.items():
            setattr(node, name, value)
        for name, value in (inputs or {}).items():
            node.inputs[name].default_value = value
        return node

    def link(self, from_socket, to_node, name):
        self.tree.links.new(from_socket, next(s for s in to_node.inputs if s.enabled and s.name == name))

    def store(self, socket, name, data_type='FLOAT'):
        node = self.node("GeometryNodeStoreNamedAttribute", {"Name": name}, data_type=data_type)
        self.link(self.geometry, node, "Geometry")
        self.link(socket, node, "Value")
        self.geometry = node.outputs[0]
        self.tree.links.new(self.geometry, self.output.inputs[0])


def random_tree(detail, scale):
    tree = Tree()
    noise = tree.node("ShaderNodeTexNoise", {"Detail": detail, "Scale": scale})
    random = tree.node("ShaderNodeTexWhiteNoise")
    tree.link(noise.outputs["Color"], random, "Vector")
    tree.store(random.outputs["Value"], "result")
    return tree.tree


def blur_tree():
    tree = Tree()
    noise = tree.node("ShaderNodeTexNoise", {"Scale": 40.0})
    blur = tree.node("GeometryNodeBlurAttribute", {"Iterations": 30}, data_type='FLOAT')
    tree.link(noise.outputs[0], blur, "Value")
    tree.store(next(s for s in blur.outputs if s.enabled), "result")
    return tree.tree


def add_object(name, tree, side):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=side, y_subdivisions=side)
    obj = bpy.context.object
    obj.name = name
    obj.modifiers.new("Nodes", 'NODES').node_group = tree
    return obj


def result(obj, depsgraph):
    mesh = obj.evaluated_get(depsgraph).data
    values = np.empty(len(mesh.vertices), np.float32)
    mesh.attributes["result"].data.foreach_get("value", values)
    return values


def test_viewport():
    system.geometry_nodes_device = 'CPU'
    objects = [add_object("Viewport %d" % i, tree, 130) for i, tree in enumerate(
        (random_tree(2, 3.0), random_tree(12, 2.0), random_tree(0, 2.0), blur_tree()))]
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    expected_blur = result(objects[3], depsgraph)
    system.geometry_nodes_device = 'AUTO'
    results = {obj: [] for obj in objects}
    largest_error = 0.0
    start = time.time()
    while time.time() - start < 15:
        for obj in objects:
            obj.update_tag()
        depsgraph.update()
        for obj in objects:
            results[obj].append(result(obj, depsgraph).tobytes())
        largest_error = max(largest_error, float(np.abs(result(objects[3], depsgraph) - expected_blur).max()))
    for obj, items in results.items():
        changes = [i for i in range(1, len(items)) if items[i] != items[i - 1]]
        check(len(changes) <= 1, obj.name, len(items), "evaluations, the result changed at", changes[:10])
    check(largest_error < 1e-4, "largest difference after blurring", largest_error)
    for obj in objects:
        bpy.data.objects.remove(obj)


def test_changing_size():
    """Khi số điểm thay đổi thì cũng không được đổi thiết bị qua lại."""
    tree = random_tree(6, 4.0)
    grid = tree.nodes.new("GeometryNodeMeshGrid")
    tree.links.new(grid.outputs["Mesh"], next(n for n in tree.nodes if n.type == 'STORE_NAMED_ATTRIBUTE').inputs[0])
    obj = add_object("Size", tree, 2)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    sizes = [100 + 8 * i for i in range(50)] + [500 - 8 * i for i in range(50)]
    results = {}
    for device in ('GPU', 'CPU', 'AUTO'):
        system.geometry_nodes_device = device
        results[device] = []
        for size in sizes:
            grid.inputs["Vertices X"].default_value = size
            grid.inputs["Vertices Y"].default_value = 100
            depsgraph.update()
            results[device].append(result(obj, depsgraph))
    used = ""
    for on_gpu, on_cpu, automatic in zip(*results.values()):
        # Hai thiết bị cho số ngẫu nhiên khác nhau ở vài phần tử, nhờ vậy biết bên nào đã được dùng.
        used += "=" if np.array_equal(on_gpu, on_cpu) else "G" if np.array_equal(automatic, on_gpu) else \
            "C" if np.array_equal(automatic, on_cpu) else "?"
    known = used.replace("=", "")
    changes = sum(a != b for a, b in zip(known, known[1:]))
    check(changes <= 1 and "?" not in used, "changing size, used devices:", used)
    bpy.data.objects.remove(obj)


def test_render():
    """Các cây node mới, lần đầu được tính ngay trong lúc render."""
    objects = [add_object("Render %d" % i, tree, 140) for i, tree in enumerate((random_tree(7, 5.0), blur_tree()))]
    for obj in objects:
        # Có chuyển động để khung hình nào cũng phải tính lại.
        wave = obj.modifiers.new("Wave", 'WAVE')
        wave.height = 0.0
        obj.modifiers.move(1, 0)
    results = {obj.name: [] for obj in objects}

    def frame_changed(_scene, depsgraph):
        if depsgraph.mode == 'RENDER':
            for name, items in results.items():
                items.append(result(bpy.data.objects[name], depsgraph).tobytes())

    bpy.app.handlers.frame_change_post.append(frame_changed)
    scene.frame_start = 1
    scene.frame_end = 12
    scene.render.resolution_x = scene.render.resolution_y = 32
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.render.filepath = bpy.app.tempdir + "frame_"
    bpy.ops.render.render(animation=True)
    for name, items in results.items():
        check(len(items) == 12 and len(set(items)) == 1, name, len(items), "frames,", len(set(items)), "different results")


for obj in list(bpy.data.objects):
    if obj.type == 'MESH':
        bpy.data.objects.remove(obj)
test_viewport()
test_changing_size()
test_render()
print("RESULT", "FAILED" if failed else "OK", flush=True)
sys.exit(1 if failed else 0)
