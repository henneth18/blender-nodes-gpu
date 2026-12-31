# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the node groups that ship with Blender (scatter, array, hair, cloth, ...) on the CPU and on the GPU.

blender -b --factory-startup -P compare_assets.py -- [name filter] [--assets folder] [--json out.json]
"""
import bpy, gpu, sys, json, os, time
import numpy as np
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def option(name, default=None): return argv[argv.index(name) + 1] if name in argv else default
json_path = option("--json")
folder = option("--assets") or os.path.join(bpy.utils.resource_path('LOCAL'), "datafiles", "assets", "nodes")
filters = [a for i, a in enumerate(argv) if not a.startswith("--") and not (i and argv[i - 1] in ("--json", "--assets"))]
gpu.init(); print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get())
prefs = bpy.context.preferences.system
scene = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
rng = np.random.default_rng(3)

# --- Input geometry
SIDE = 90
def make_surface():
    me = bpy.data.meshes.new("Surface")
    x, y = np.meshgrid(np.linspace(0, 1, SIDE), np.linspace(0, 1, SIDE), indexing="ij")
    co = np.stack([x * 4 - 2, y * 4 - 2, 0.2 * np.sin(x * 9) * np.cos(y * 7)], -1).reshape(-1, 3)
    i = np.arange(SIDE * SIDE).reshape(SIDE, SIDE)
    faces = np.stack([i[:-1, :-1], i[1:, :-1], i[1:, 1:], i[:-1, 1:]], -1).reshape(-1, 4)
    me.from_pydata(co.tolist(), [], faces.tolist())
    uv = me.uv_layers.new(name="UVMap")
    corner = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", corner)
    uv.uv.foreach_set("vector", np.stack([x, y], -1).reshape(-1, 2)[corner].astype(np.float32).ravel())
    a = me.attributes.new("rest_position", 'FLOAT_VECTOR', 'POINT'); a.data.foreach_set("vector", co.astype(np.float32).ravel())
    ob = bpy.data.objects.new("Surface", me); scene.collection.objects.link(ob); ob.add_rest_position_attribute = True; return ob
surface = make_surface()
CURVES, POINTS = 2500, 9
def make_hair():
    data = bpy.data.hair_curves.new("Hair"); data.add_curves([POINTS] * CURVES)
    uv = rng.uniform(0.03, 0.97, (CURVES, 2)); t = np.linspace(0, 1, POINTS)[None, :, None]
    x, y = uv[:, 0], uv[:, 1]
    root = np.stack([x * 4 - 2, y * 4 - 2, 0.2 * np.sin(x * 9) * np.cos(y * 7)], -1)[:, None, :]
    direction = np.stack([rng.normal(0, 0.05, CURVES), rng.normal(0, 0.05, CURVES), rng.uniform(0.2, 0.4, CURVES)], -1)[:, None, :]
    co = root + direction * t + np.stack([0.03 * np.sin(5 * t[..., 0] + x[:, None] * 30), 0 * t[..., 0] + 0 * x[:, None], 0 * t[..., 0] + 0 * x[:, None]], -1)
    data.points.foreach_set("position", co.astype(np.float32).ravel())
    a = data.attributes.new("surface_uv_coordinate", 'FLOAT2', 'CURVE'); a.data.foreach_set("vector", uv.astype(np.float32).ravel())
    r = data.attributes.new("radius", 'FLOAT', 'POINT'); r.data.foreach_set("value", np.full(CURVES * POINTS, 0.004, np.float32))
    data.surface = surface; data.surface_uv_map = "UVMap"; return data
hair = make_hair()
small = bpy.data.meshes.new("Small"); small.from_pydata([(0, 0, 0), (0.05, 0, 0), (0, 0.05, 0), (0, 0, 0.05)], [], [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)])
instance = bpy.data.objects.new("Instance", small); scene.collection.objects.link(instance)
curve = bpy.data.curves.new("Path", 'CURVE'); curve.dimensions = '3D'
for k in range(60):
    s = curve.splines.new('POLY'); s.points.add(149)
    t = np.linspace(0, 6, 150); s.points.foreach_set("co", np.stack([np.cos(t + k) * (1 + k * 0.05), np.sin(t + k), t * 0.2 + k * 0.1, np.ones(150)], -1).astype(np.float32).ravel())

# Settings that result in enough elements to use the GPU
RANDOM = {"Randomize": True, "Randomize Offset": (0.1, 0.2, 0.1), "Randomize Rotation": (1.0, 0.5, 2.0), "Randomize Scale": 0.4, "Seed": 5}
SETTINGS = {
    "Scatter on Surface": {"Density": 1200.0, "Surface Offset": 0.1, **RANDOM},
    "Array": {"Count": 12000, "Realize Instances": False, **RANDOM},
    "Instance on Elements": {"Instance On": "Faces", "Scale by Face Area": True, "Surface Offset": 0.02},
    "Generate Hair Curves": {"Density": 200.0, "Hair Length": 0.3},
}

PROP = {'FLOAT_VECTOR': ("vector", 3), 'FLOAT2': ("vector", 2), 'FLOAT_COLOR': ("color", 4), 'BYTE_COLOR': ("color", 4), 'FLOAT4X4': ("value", 16), 'QUATERNION': ("value", 4), 'INT32_2D': ("value", 2), 'INT16_2D': ("value", 2)}
def read_component(c):
    r = {}
    if c is None: return r
    for a in c.attributes:
        if a.data_type == 'STRING': continue
        p, k = PROP.get(a.data_type, ("value", 1)); n = len(a.data)
        d = np.empty(n * k, np.float32 if a.data_type in ('FLOAT', 'FLOAT_VECTOR', 'FLOAT2', 'FLOAT_COLOR', 'BYTE_COLOR', 'FLOAT4X4', 'QUATERNION') else bool if a.data_type == 'BOOLEAN' else np.int32)
        a.data.foreach_get(p, d); r[a.name] = (a.domain, a.data_type, d.reshape(n, k))
    return r

def evaluate(device, group, data, frames, nudge=False):
    """Use a new object every time to start with an empty simulation cache."""
    points = data.vertices if isinstance(data, bpy.types.Mesh) else data.points if data is hair else None
    if nudge and points is None: return None
    if nudge:  # The smallest possible change of the input
        name = "position" if data is hair else "co"; old = np.empty(len(points) * 3, np.float32); points.foreach_get(name, old)
        points.foreach_set(name, np.nextafter(old, np.float32(np.inf)))
    prefs.geometry_nodes_device = device; prefs.geometry_nodes_gpu_statistics_reset()
    obj = bpy.data.objects.new("Test", data); scene.collection.objects.link(obj); obj.add_rest_position_attribute = True
    if data is hair: obj.parent = surface
    mod = obj.modifiers.new("Test", 'NODES'); mod.node_group = group
    for item in group.interface.items_tree:
        if item.item_type != 'SOCKET' or item.in_out != 'INPUT': continue
        value = {'NodeSocketObject': surface if "urface" in item.name else instance, 'NodeSocketCollection': None}.get(item.socket_type)
        socket = getattr(mod.properties.inputs, item.identifier, None)
        if value: socket.value = value
        if item.name in ("UV Map", "Surface UV Map") and item.socket_type == 'NodeSocketVector':
            socket.type = 'ATTRIBUTE'; socket.attribute_name = "UVMap"
        setting = SETTINGS.get(group.name, {}).get(item.name)
        if setting is not None and not (item.name == "Randomize Scale" and item.socket_type != 'NodeSocketFloat'): socket.value = setting
    start = time.time()
    for frame in frames: scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get(); g = obj.evaluated_get(dg).evaluated_geometry(); duration = time.time() - start
    r = {"mesh": read_component(g.mesh), "points": read_component(g.pointcloud), "curves": read_component(g.curves), "instances": read_component(g.instances_pointcloud())}
    r["instances"].pop("position", None)  # Not a real attribute here, "instance_transform" is compared instead
    warnings = sorted({w.message for w in mod.node_warnings})
    bpy.data.objects.remove(obj)
    if nudge: points.foreach_set(name, old)
    return r, json.loads(prefs.geometry_nodes_gpu_statistics), duration, warnings

def difference(a, b):
    """Return (list of attributes that are different, largest error, number of different elements)."""
    out = []; largest = 0.0; total = 0
    for c in a:
        if a[c].keys() != b[c].keys(): out.append(f"{c}: attributes {sorted(a[c].keys() ^ b[c].keys())}"); continue
        for name in a[c]:
            x, y = a[c][name], b[c][name]
            if x[:2] != y[:2] or x[2].shape != y[2].shape: out.append(f"{c}.{name}: {x[2].shape} {y[2].shape}"); total += len(x[2]); continue
            if x[2].dtype == np.float32:
                with np.errstate(all='ignore'): e = np.abs(x[2].astype(float) - y[2]) / np.maximum(1, np.abs(x[2])); e[(x[2] == y[2]) | (np.isnan(x[2]) & np.isnan(y[2]))] = 0
                m = float(np.nanmax(e, initial=0)); k = int((e > 1e-3).any(1).sum()); largest = max(largest, m); total += k
                if k > max(2, len(e) // 500): out.append(f"{c}.{name}: {k}/{len(e)} max {m:.2g}")
            else:
                k = int((x[2] != y[2]).any(1).sum()); total += k
                if k > max(2, len(x[2]) // 500): out.append(f"{c}.{name}: {k}/{len(x[2])} differ")
    return out, largest, total
def elements(r): return {c: next((len(v[2]) for v in r[c].values()), 0) for c in r if r[c]}

report = {}
for name in ("geometry_nodes_essentials.blend", "geometry_nodes_dynamics_assets.blend", "procedural_hair_node_assets.blend"):
    path = os.path.join(folder, name)
    if not os.path.exists(path) or os.path.getsize(path) < 1000: print("MISSING", path); continue
    with bpy.data.libraries.load(path, link=False) as (src, dst): dst.node_groups = src.node_groups
    for group in list(dst.node_groups):
        if group is None or group.bl_idname != 'GeometryNodeTree' or not group.is_modifier: continue
        if filters and not any(f.lower() in group.name.lower() for f in filters): continue
        data = hair if "Hair" in group.name or "Curve Points" in group.name or "Segment Length" in group.name or "Guide" in group.name else curve if group.name == "Curve to Tube" else surface.data
        if group.name.startswith("Generate Hair"): data = surface.data
        if group.name == "Array": data = small
        frames = range(1, 5) if "Dynamics" in group.name else (1,)
        a, _, cpu_time, warnings = evaluate('CPU', group, data, frames)
        b, st, gpu_time, _ = evaluate('GPU', group, data, frames)
        d, largest, count = difference(a, b); note = ""
        if d:
            # Some groups contain comparisons or random numbers that amplify every rounding difference. Then it's fine when the
            # result on the CPU changes at least as much after the smallest possible change of the input.
            nudged = evaluate('CPU', group, data, frames, nudge=True); nudged = difference(a, nudged[0])[2] if nudged else 0
            note = f"{count} elements differ, {nudged} after a tiny change on the CPU: {' '.join(d[:3])}"
            if count <= nudged: d = []
        ok = not d and not st["failures"]
        report[group.name] = {"ok": ok, "gpu": st["gpu"], "cpu": st["cpu"], "unsupported": st["unsupported_functions"], "difference": d, "largest": largest, "warnings": warnings}
        print("ok  " if ok else "FAIL", f"{group.name:34s} GPU {st['gpu']['evaluations']:3d}x CPU {st['cpu']['evaluations']:3d}x  shaders {st['compiled_shaders']:3d}  max difference {largest:.1e} ", elements(a), st["unsupported_functions"] or "", note, warnings or "", flush=True)
fails = [k for k, v in report.items() if not v["ok"]]
print("TOTAL", len(report), "node groups, used GPU", sum(1 for v in report.values() if v["gpu"]["evaluations"]), "failed", len(fails), fails)
if json_path: json.dump(report, open(json_path, "w"), indent=1)
if fails: sys.exit(1)
