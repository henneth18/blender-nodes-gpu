# SPDX-License-Identifier: GPL-3.0-or-later
"""Đo thời gian tính Geometry Nodes trên CPU và GPU của máy này, trong một scene tạm."""

import json
import time

import bpy
import gpu

SIZES = {
    'QUICK': (1_000_000,),
    'FULL': (100_000, 1_000_000, 4_000_000),
}


class _Tree:
    """Node group nhỏ: Input > Store Named Attribute > Output, nhờ vậy Blender buộc phải tính."""

    def __init__(self, name):
        self.tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
        for in_out in ('INPUT', 'OUTPUT'):
            self.tree.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
        self.input = self.tree.nodes.new("NodeGroupInput")
        self.output = self.tree.nodes.new("NodeGroupOutput")

    def node(self, idname, **settings):
        node = self.tree.nodes.new(idname)
        for key, value in settings.items():
            setattr(node, key, value)
        return node

    def link(self, from_socket, to_socket):
        self.tree.links.new(from_socket, to_socket)

    def store(self, socket, data_type='FLOAT'):
        node = self.node("GeometryNodeStoreNamedAttribute", data_type=data_type, domain='POINT')
        node.inputs["Name"].default_value = "result"
        self.link(self.input.outputs[0], node.inputs["Geometry"])
        self.link(socket, next(s for s in node.inputs if s.enabled and s.name == "Value"))
        self.link(node.outputs[0], self.output.inputs[0])
        return self.tree


def _noise(detail):
    t = _Tree("GPU Benchmark Noise")
    node = t.node("ShaderNodeTexNoise", noise_dimensions='3D')
    node.inputs["Detail"].default_value = detail
    return t.store(node.outputs[0])


def _voronoi():
    t = _Tree("GPU Benchmark Voronoi")
    node = t.node("ShaderNodeTexVoronoi", voronoi_dimensions='3D', feature='SMOOTH_F1')
    return t.store(node.outputs["Distance"])


def _math():
    t = _Tree("GPU Benchmark Math")
    xyz = t.node("ShaderNodeSeparateXYZ")
    t.link(t.node("GeometryNodeInputPosition").outputs[0], xyz.inputs[0])
    value = xyz.outputs[0]
    for i in range(20):
        node = t.node("ShaderNodeMath", operation=('SINE', 'MULTIPLY_ADD', 'POWER', 'ADD')[i % 4])
        t.link(value, node.inputs[0])
        node.inputs[1].default_value = 1.1 + i * 0.01
        node.inputs[2].default_value = 0.2
        value = node.outputs[0]
    return t.store(value)


def _proximity(target):
    t = _Tree("GPU Benchmark Proximity")
    info = t.node("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value = target
    node = t.node("GeometryNodeProximity", target_element='FACES')
    t.link(info.outputs["Geometry"], node.inputs[0])
    return t.store(node.outputs["Distance"])


def _blur():
    t = _Tree("GPU Benchmark Blur")
    node = t.node("GeometryNodeBlurAttribute", data_type='FLOAT_VECTOR')
    node.inputs["Iterations"].default_value = 50
    t.link(t.node("GeometryNodeInputPosition").outputs[0],
           next(s for s in node.inputs if s.enabled and s.name == "Value"))
    return t.store(next(s for s in node.outputs if s.enabled), 'FLOAT_VECTOR')


class Benchmark:
    def __init__(self, context):
        self.system = context.preferences.system
        self.old_device = self.system.geometry_nodes_device
        self.scene = bpy.data.scenes.new("GPU Benchmark")
        self.view_layer = self.scene.view_layers[0]
        # Dữ liệu đã có trong file, để cuối cùng chỉ xóa những gì bài đo tạo ra.
        self.old_data = {name: set(getattr(bpy.data, name)) for name in ("objects", "meshes", "node_groups")}

    def cleanup(self):
        self.system.geometry_nodes_device = self.old_device
        bpy.data.scenes.remove(self.scene)
        for name, old in self.old_data.items():
            bpy.data.batch_remove([item for item in getattr(bpy.data, name) if item not in old])

    def add_object(self, name, mesh=None):
        obj = bpy.data.objects.new(name, mesh or bpy.data.meshes.new(name))
        self.scene.collection.objects.link(obj)
        return obj

    def make_mesh(self, name, idname, socket_values):
        """Tạo mesh bằng một node, nhanh hơn nhiều so với tạo từ Python."""
        t = _Tree("GPU Benchmark Source")
        node = t.node(idname)
        for key, value in socket_values.items():
            node.inputs[key].default_value = value
        t.link(node.outputs["Mesh"], t.output.inputs[0])
        obj = self.add_object(name)
        obj.modifiers.new("Source", 'NODES').node_group = t.tree
        self.view_layer.update()
        depsgraph = self.view_layer.depsgraph
        obj.data = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), depsgraph=depsgraph)
        obj.modifiers.clear()
        return obj

    def measure(self, obj, device, repeats):
        """Thời gian ngắn nhất tính bằng mili giây. Lần đầu không tính vì còn biên dịch shader."""
        self.system.geometry_nodes_device = device
        best = float("inf")
        for i in range(repeats + 1):
            obj.update_tag()
            start = time.perf_counter()
            self.view_layer.update()
            duration = time.perf_counter() - start
            if i > 0:
                best = min(best, duration)
        return best * 1000

    def run(self, sizes, progress=lambda factor: None):
        """Trả về danh sách (tên, số điểm, ms trên CPU, ms trên GPU hoặc None nếu GPU không chạy được)."""
        target = self.make_mesh("GPU Benchmark Target", "GeometryNodeMeshUVSphere",
                                {"Segments": 512, "Rings": 256, "Radius": 1.5})
        target.hide_viewport = False
        faces = len(target.data.polygons)
        tests = (
            ("Noise, Detail 2", lambda: _noise(2)),
            ("Noise, Detail 10", lambda: _noise(10)),
            ("Voronoi Smooth F1", _voronoi),
            ("20 node Math", _math),
            ("Geometry Proximity, %d mặt" % faces, lambda: _proximity(target)),
            ("Blur Attribute, 50 lần", _blur),
        )
        results = []
        step = 0
        for size in sizes:
            side = int(size ** 0.5)
            obj = self.make_mesh("GPU Benchmark Grid", "GeometryNodeMeshGrid",
                                 {"Vertices X": side, "Vertices Y": side, "Size X": 4.0, "Size Y": 4.0})
            modifier = obj.modifiers.new("Test", 'NODES')
            repeats = 2 if size > 1_000_000 else 3
            for name, make_tree in tests:
                modifier.node_group = make_tree()
                on_cpu = self.measure(obj, 'CPU', repeats)
                self.system.geometry_nodes_gpu_statistics_reset()
                on_gpu = self.measure(obj, 'GPU', repeats)
                stats = json.loads(self.system.geometry_nodes_gpu_statistics)
                if not stats["gpu"]["evaluations"] or stats["failures"]:
                    on_gpu = None
                results.append((name, len(obj.data.vertices), on_cpu, on_gpu))
                step += 1
                progress(step / (len(tests) * len(sizes)))
            bpy.data.objects.remove(obj)
        return results


def as_text(results):
    lines = [
        "Blender %s" % bpy.app.version_string,
        "%s, %s" % (gpu.platform.renderer_get(), gpu.platform.backend_type_get()),
        "",
        "%-36s %10s %10s %10s %12s" % ("Bài đo", "Số điểm", "CPU (ms)", "GPU (ms)", "CPU / GPU"),
    ]
    for name, points, on_cpu, on_gpu in results:
        if on_gpu is None:
            lines.append("%-36s %10d %10.1f %10s %12s" % (name, points, on_cpu, "lỗi", ""))
        else:
            lines.append("%-36s %10d %10.1f %10.1f %11.1fx" % (name, points, on_cpu, on_gpu, on_cpu / on_gpu))
    lines += [
        "",
        "Thời gian là của cả modifier, gồm cả chép mesh và chuyển dữ liệu giữa CPU và GPU.",
        "CPU / GPU lớn hơn 1 là GPU nhanh hơn. Chế độ Tự động sẽ tự chọn bên nhanh hơn.",
    ]
    return "\n".join(lines) + "\n"


def run(context, size='QUICK', progress=lambda factor: None):
    benchmark = Benchmark(context)
    try:
        return benchmark.run(SIZES[size], progress)
    finally:
        benchmark.cleanup()
