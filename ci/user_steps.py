"""Làm đúng các bước trong HUONG-DAN.txt trên một cửa sổ thật.

blender --python user_steps.py -- first|second <thư mục ghi ảnh>
"""
import os
import subprocess
import sys
import traceback

import bpy

stage, out = sys.argv[sys.argv.index("--") + 1:][:2]
system = bpy.context.preferences.system


if stage == "first":
    bpy.context.preferences.view.show_splash = False


def finish(code):
    print("USER STEPS", stage, "OK" if code == 0 else "FAILED", flush=True)
    sys.stdout.flush()
    if code:
        os._exit(code)
    bpy.ops.wm.quit_blender()


def area_of(kind, window=None):
    window = window or bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == kind:
            return window, area
    raise RuntimeError("no area " + kind)


def show_gpu_tab(kind):
    window, area = area_of(kind)
    area.spaces.active.show_region_ui = True
    area.tag_redraw()
    return window, area


def select_gpu_tab(kind):
    window, area = area_of(kind)
    region = next(r for r in area.regions if r.type == 'UI')
    region.active_panel_category = 'GPU'
    area.tag_redraw()


def screenshot(name):
    """Chụp cả màn hình bằng công cụ của hệ điều hành."""
    path = os.path.join(out, name)
    if sys.platform == 'win32':
        code = ("Add-Type -AssemblyName System.Windows.Forms, System.Drawing;"
                "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
                "$i = New-Object System.Drawing.Bitmap $b.Width, $b.Height;"
                "[System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size);"
                f"$i.Save('{path}')")
        subprocess.run(["powershell", "-NoProfile", "-Command", code], check=True)
    else:
        subprocess.run(["import", "-window", "root", path], check=True)
    print("saved", name, flush=True)


def first_steps():
    yield
    print("Blender", bpy.app.version_string, "config:", bpy.utils.user_resource('CONFIG'))
    print("device before:", system.geometry_nodes_device)
    assert bpy.ops.preferences.addon_enable(module="gpu_nodes_helper") == {'FINISHED'}
    show_gpu_tab('VIEW_3D')
    yield
    yield
    select_gpu_tab('VIEW_3D')
    yield
    assert bpy.ops.gpu_helper.enable() == {'FINISHED'}

    # Một cây node đơn giản với nhiễu và Subdivision Surface.
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=300, y_subdivisions=300)
    ob = bpy.context.object
    tree = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
    tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    nodes = tree.nodes
    group_in, group_out = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    move, noise = nodes.new('GeometryNodeSetPosition'), nodes.new('ShaderNodeTexNoise')
    combine = nodes.new('ShaderNodeCombineXYZ')
    group_in.location, move.location, group_out.location = (-300, 100), (0, 100), (300, 100)
    noise.location, combine.location = (-500, -100), (-250, -100)
    noise.inputs["Scale"].default_value = 3.0
    tree.links.new(group_in.outputs[0], move.inputs["Geometry"])
    tree.links.new(move.outputs[0], group_out.inputs[0])
    tree.links.new(noise.outputs[0], combine.inputs["Z"])
    tree.links.new(combine.outputs[0], move.inputs["Offset"])
    ob.modifiers.new("Nodes", 'NODES').node_group = tree
    ob.modifiers.new("Subdivision", 'SUBSURF').levels = 2
    ob.modifiers.active = ob.modifiers["Nodes"]
    # Một cây node chậm để thử "Dừng khi đang kéo".
    slow = bpy.data.node_groups.new("Slow", 'GeometryNodeTree')
    for in_out in ('INPUT', 'OUTPUT'):
        slow.interface.new_socket("Geometry", in_out=in_out, socket_type='NodeSocketGeometry')
    subdivide = slow.nodes.new("GeometryNodeSubdivideMesh")
    subdivide.inputs["Level"].default_value = 9
    slow.links.new(slow.nodes.new("NodeGroupInput").outputs[0], subdivide.inputs[0])
    slow.links.new(subdivide.outputs[0], slow.nodes.new("NodeGroupOutput").inputs[0])
    slow_object = bpy.data.objects.new("Dây leo", bpy.data.meshes["Cube"].copy())
    bpy.context.collection.objects.link(slow_object)
    slow_object.location = (0, 3, 0)
    slow_object.modifiers.new("Slow", 'NODES').node_group = slow
    assert bpy.ops.gpu_helper.toggle_pause(object_name="Dây leo") == {'FINISHED'}
    for node in nodes:
        node.select = node == noise
    nodes.active = noise
    yield

    window, area = area_of('DOPESHEET_EDITOR') if any(
        a.type == 'DOPESHEET_EDITOR' for a in bpy.context.window_manager.windows[0].screen.areas) else area_of('TIMELINE')
    view = area_of('VIEW_3D')[1]
    region = next(r for r in view.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=window, area=view, region=region):
        bpy.ops.screen.area_split(direction='HORIZONTAL', factor=0.45)
    yield
    areas = [a for a in window.screen.areas if a.type == 'VIEW_3D']
    low = min(areas, key=lambda a: a.y)
    low.type = 'NODE_EDITOR'
    low.ui_type = 'GeometryNodeTree'
    low.spaces.active.node_tree = tree
    yield
    show_gpu_tab('NODE_EDITOR')
    show_gpu_tab('VIEW_3D')
    for _ in range(4):
        area_of('NODE_EDITOR')[1].tag_redraw()
        yield
    print("tree in the editor:", area_of('NODE_EDITOR')[1].spaces.active.edit_tree)
    select_gpu_tab('NODE_EDITOR')
    select_gpu_tab('VIEW_3D')
    system.geometry_nodes_device = 'GPU'
    for i in range(6):
        noise.inputs["Scale"].default_value = 3.0 + i * 0.2
        yield
    screenshot("window.png")
    yield
    bpy.ops.screen.userpref_show(section='VIEWPORT')
    yield
    yield
    screenshot("preferences.png")
    yield
    system.geometry_nodes_device = 'AUTO'
    assert bpy.ops.wm.save_userpref() == {'FINISHED'}
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "test.blend"))


def second_steps():
    yield
    print("addon enabled after restart:", "gpu_nodes_helper" in bpy.context.preferences.addons)
    print("device:", system.geometry_nodes_device, "subdivision on GPU:", system.use_gpu_subdivision)
    assert "gpu_nodes_helper" in bpy.context.preferences.addons
    assert system.geometry_nodes_device == 'AUTO' and system.use_gpu_subdivision
    bpy.ops.wm.open_mainfile(filepath=os.path.join(out, "test.blend"))
    paused = bpy.data.objects["Dây leo"].get("pause_geometry_nodes_while_moving")
    print("pause option after opening the file:", paused)
    assert paused is True


steps = first_steps() if stage == "first" else second_steps()


def tick():
    try:
        next(steps)
        return 0.5
    except StopIteration:
        finish(0)
    except BaseException:
        traceback.print_exc()
        finish(1)
    return None


bpy.app.timers.register(tick, first_interval=2.0, persistent=True)
