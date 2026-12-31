# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "GPU Nodes Helper",
    "author": "henneth18",
    "version": (1, 1, 0),
    "blender": (4, 5, 0),
    "location": "3D Viewport > Sidebar > GPU",
    "description": "Turn on every GPU option and find out what still runs on the CPU",
    "doc_url": "https://github.com/henneth18/blender-nodes-gpu",
    "category": "System",
}

import json

import bpy
from bpy.props import EnumProperty, StringProperty

from . import benchmark, gpu_settings, node_support, slow_nodes, subdivision

# Giá trị cũ của các thiết lập, để nút Khôi phục dùng trong phiên làm việc này.
_changes = []

_benchmark_text_name = "GPU Benchmark"
_benchmark_results = []


class GPUHELPER_OT_enable(bpy.types.Operator):
    """Bật GPU cho Geometry Nodes (bản đã vá), Subdivision, Compositor, Cycles và khử nhiễu"""
    bl_idname = "gpu_helper.enable"
    bl_label = "Bật GPU toàn bộ"
    bl_options = {'REGISTER'}

    node_device: EnumProperty(
        name="Geometry Nodes",
        items=(('AUTO', "Tự động", "Đo thời gian và chọn thiết bị nhanh hơn"),
               ('GPU', "Luôn GPU", "Dùng GPU mỗi khi node hỗ trợ, kể cả khi CPU nhanh hơn")),
        default='AUTO',
    )

    def execute(self, _context):
        changes = gpu_settings.enable_all(bpy.data.scenes, self.node_device)
        _changes.extend(changes)
        if changes:
            self.report({'INFO'}, "Đã đổi %d thiết lập sang GPU" % len(changes))
        else:
            self.report({'INFO'}, "Mọi thiết lập đã dùng GPU từ trước")
        return {'FINISHED'}


class GPUHELPER_OT_restore(bpy.types.Operator):
    """Đưa các thiết lập về như trước khi bấm Bật GPU toàn bộ"""
    bl_idname = "gpu_helper.restore"
    bl_label = "Khôi phục thiết lập cũ"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, _context):
        return bool(_changes)

    def execute(self, _context):
        count = gpu_settings.restore(_changes)
        _changes.clear()
        self.report({'INFO'}, "Đã khôi phục %d thiết lập" % count)
        return {'FINISHED'}


class GPUHELPER_OT_move_subdivision(bpy.types.Operator):
    """Đưa Subdivision xuống cuối để chạy trên GPU. Hình dạng có thể đổi nhẹ vì thứ tự tính thay đổi"""
    bl_idname = "gpu_helper.move_subdivision"
    bl_label = "Đưa Subdivision xuống cuối"
    bl_options = {'REGISTER', 'UNDO'}

    object_name: StringProperty(options={'HIDDEN'})

    def execute(self, _context):
        obj = bpy.data.objects.get(self.object_name)
        info = subdivision.analyze(obj) if obj else None
        if info is None:
            self.report({'WARNING'}, "Không tìm thấy modifier Subdivision")
            return {'CANCELLED'}
        if obj.library or obj.override_library:
            self.report({'WARNING'}, "Object được link từ file khác, không sửa được")
            return {'CANCELLED'}
        if not subdivision.move_to_end(obj, info["modifier"]):
            return {'CANCELLED'}
        self.report({'INFO'}, "%s: đã đưa %s xuống cuối" % (obj.name, info["modifier"]))
        return {'FINISHED'}


class GPUHELPER_OT_reset_statistics(bpy.types.Operator):
    """Đếm lại từ đầu"""
    bl_idname = "gpu_helper.reset_statistics"
    bl_label = "Đếm lại"

    @classmethod
    def poll(cls, _context):
        return gpu_settings.has_node_gpu_support()

    def execute(self, context):
        context.preferences.system.geometry_nodes_gpu_statistics_reset()
        return {'FINISHED'}


class GPUHELPER_OT_toggle_pause(bpy.types.Operator):
    """Trong lúc kéo vật bằng chuột, giữ nguyên hình đang có. Thả chuột thì mới tính lại cây node"""
    bl_idname = "gpu_helper.toggle_pause"
    bl_label = "Dừng khi đang kéo"
    bl_options = {'REGISTER', 'UNDO'}

    object_name: StringProperty(options={'HIDDEN'})

    def execute(self, _context):
        obj = bpy.data.objects.get(self.object_name)
        if obj is None or not slow_nodes.toggle_pause(obj):
            self.report({'WARNING'}, "Không đổi được thiết lập của object này")
            return {'CANCELLED'}
        return {'FINISHED'}


class GPUHELPER_OT_benchmark(bpy.types.Operator):
    """Đo thời gian của vài node nặng trên CPU và GPU. Blender đứng yên trong lúc đo"""
    bl_idname = "gpu_helper.benchmark"
    bl_label = "Đo tốc độ CPU và GPU"

    size: EnumProperty(
        name="Bài đo",
        items=(('QUICK', "Nhanh", "1 triệu điểm"),
               ('FULL', "Đầy đủ", "100 nghìn, 1 triệu và 4 triệu điểm, có thể mất vài phút")),
        default='QUICK',
    )

    @classmethod
    def poll(cls, _context):
        return gpu_settings.has_node_gpu_support()

    def invoke(self, context, _event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        manager = context.window_manager
        manager.progress_begin(0, 100)
        try:
            results = benchmark.run(context, self.size, lambda factor: manager.progress_update(factor * 100))
        finally:
            manager.progress_end()
        text = bpy.data.texts.get(_benchmark_text_name) or bpy.data.texts.new(_benchmark_text_name)
        text.clear()
        text.write(benchmark.as_text(results))
        _benchmark_results[:] = results
        self.report({'INFO'}, "Đo xong, kết quả nằm trong text \"%s\"" % text.name)
        return {'FINISHED'}


class _Panel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "GPU"


class GPUHELPER_PT_main(_Panel, bpy.types.Panel):
    bl_label = "GPU"

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        for name, enabled, note in gpu_settings.status(context.scene):
            split = col.split(factor=0.6)
            split.label(text=name, icon='CHECKMARK' if enabled else 'X')
            sub = split.row()
            sub.active = False
            sub.label(text=note)
        col = layout.column(align=True)
        col.scale_y = 1.3
        col.operator("gpu_helper.enable", icon='MEMORY')
        layout.operator("gpu_helper.restore", icon='LOOP_BACK')
        if gpu_settings.has_node_gpu_support():
            layout.prop(context.preferences.system, "geometry_nodes_device", text="Node", expand=False)


class GPUHELPER_PT_subdivision(_Panel, bpy.types.Panel):
    bl_label = "Subdivision"
    bl_parent_id = "GPUHELPER_PT_main"

    def draw(self, context):
        layout = self.layout
        found = False
        depsgraph = context.evaluated_depsgraph_get()
        for obj in context.selected_objects or [context.object]:
            info = subdivision.analyze(obj, depsgraph) if obj else None
            if info is None:
                continue
            found = True
            box = layout.box()
            box.label(text="%s: %s" % (info["object"], "GPU" if info["gpu"] else "CPU"),
                      icon='CHECKMARK' if info["gpu"] else 'X')
            for reason in info["reasons"]:
                box.label(text=reason)
            if info["can_move"]:
                box.operator("gpu_helper.move_subdivision").object_name = info["object"]
        if not found:
            layout.label(text="Chọn object có modifier Subdivision")


def _draw_node_counts(layout, tree):
    counts, cpu_nodes = node_support.count_nodes(tree)
    box = layout.box()
    box.label(text=tree.name, icon='GEOMETRY_NODES')
    box.label(text="Tính trên GPU: %d node" % counts["GPU"])
    box.label(text="CPU, đầu vào tính trên GPU: %d node" % counts["FIELDS"])
    box.label(text="Hoàn toàn trên CPU: %d node" % counts["CPU"])
    for name, count in sorted(cpu_nodes.items(), key=lambda item: (-item[1], item[0]))[:12]:
        box.label(text="    %s%s" % (name, " x%d" % count if count > 1 else ""))


class GPUHELPER_PT_nodes(_Panel, bpy.types.Panel):
    bl_label = "Geometry Nodes"
    bl_parent_id = "GPUHELPER_PT_main"

    def draw(self, context):
        layout = self.layout
        obj = context.object
        trees = [m.node_group for m in obj.modifiers if m.type == 'NODES' and m.node_group] if obj else []
        if not trees:
            layout.label(text="Chọn object có Geometry Nodes")
        for tree in trees:
            _draw_node_counts(layout, tree)
        if not gpu_settings.has_node_gpu_support():
            layout.label(text="Bản Blender này chưa tính node trên GPU", icon='INFO')
            return
        try:
            stats = json.loads(context.preferences.system.geometry_nodes_gpu_statistics)
        except ValueError:
            return
        box = layout.box()
        box.label(text="Từ lúc mở Blender")
        for key, name in (("gpu", "GPU"), ("cpu", "CPU")):
            item = stats[key]
            box.label(text="%s: %d lần, %.2f triệu phần tử, %.0f ms" % (
                name, item["evaluations"], item["elements"] / 1e6, item["seconds"] * 1e3))
        if stats["failures"]:
            box.label(text="GPU lỗi %d lần, đã dùng CPU thay" % stats["failures"], icon='ERROR')
        for name, count in sorted(stats["unsupported_functions"].items(), key=lambda item: -item[1])[:6]:
            box.label(text="Chưa hỗ trợ: %s (%d)" % (name, count))
        box.operator("gpu_helper.reset_statistics", icon='FILE_REFRESH')


class GPUHELPER_PT_slow_nodes(_Panel, bpy.types.Panel):
    bl_label = "Khi đang kéo vật"
    bl_parent_id = "GPUHELPER_PT_main"

    @classmethod
    def poll(cls, context):
        return slow_nodes.is_supported(context.preferences.system)

    def draw(self, context):
        layout = self.layout
        objects = slow_nodes.find(context.view_layer)
        if not objects:
            layout.label(text="Không có cây node nào chậm")
            return
        layout.label(text="Dừng tính, thả chuột mới tính lại:")
        col = layout.column(align=True)
        for obj, seconds in objects:
            is_paused = slow_nodes.is_pause_enabled(obj)
            col.operator("gpu_helper.toggle_pause",
                         text="%s (%.1f giây)" % (obj.name, seconds),
                         icon='CHECKBOX_HLT' if is_paused else 'CHECKBOX_DEHLT',
                         depress=is_paused).object_name = obj.name


class GPUHELPER_PT_node_editor(bpy.types.Panel):
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "GPU"
    bl_label = "GPU"

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return space.tree_type == 'GeometryNodeTree' and space.edit_tree is not None

    def draw(self, context):
        layout = self.layout
        node = context.active_node
        if node is not None and node.select:
            text, icon, note = node_support.describe(node)
            box = layout.box()
            box.label(text=node.bl_label or node.bl_idname, icon='NODE')
            box.label(text=text, icon=icon)
            if note:
                box.label(text=note)
        _draw_node_counts(layout, context.space_data.edit_tree)


class GPUHELPER_PT_benchmark(_Panel, bpy.types.Panel):
    bl_label = "Đo tốc độ"
    bl_parent_id = "GPUHELPER_PT_main"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, _context):
        return gpu_settings.has_node_gpu_support()

    def draw(self, _context):
        layout = self.layout
        layout.operator("gpu_helper.benchmark", icon='TIME')
        for name, points, on_cpu, on_gpu in _benchmark_results:
            box = layout.box()
            box.label(text="%s (%.1f triệu điểm)" % (name, points / 1e6))
            if on_gpu is None:
                box.label(text="GPU không chạy được, xem System Console", icon='ERROR')
            else:
                box.label(text="CPU %.0f ms, GPU %.0f ms: %.1fx" % (on_cpu, on_gpu, on_cpu / on_gpu))


classes = (
    GPUHELPER_OT_enable,
    GPUHELPER_OT_restore,
    GPUHELPER_OT_move_subdivision,
    GPUHELPER_OT_reset_statistics,
    GPUHELPER_OT_toggle_pause,
    GPUHELPER_OT_benchmark,
    GPUHELPER_PT_main,
    GPUHELPER_PT_slow_nodes,
    GPUHELPER_PT_subdivision,
    GPUHELPER_PT_nodes,
    GPUHELPER_PT_benchmark,
    GPUHELPER_PT_node_editor,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    _changes.clear()
