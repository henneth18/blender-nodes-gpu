# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare geometry nodes whose field inputs are computed on the CPU and on the GPU.

blender -b --factory-startup [--gpu-backend vulkan] -P compare_geometry.py -- [node filter] [--json out.json]
"""
import bpy, gpu, sys, json, os, time
import numpy as np
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
json_path = argv[argv.index("--json") + 1] if "--json" in argv else None
filters = [a for a in argv if not a.startswith("--") and a != json_path]
prefs = bpy.context.preferences.system
HAS_GPU = "geometry_nodes_device" in prefs.bl_rna.properties
if HAS_GPU:
    gpu.init(); print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get())
SOCK = {'VALUE', 'INT', 'BOOLEAN', 'VECTOR', 'RGBA', 'ROTATION', 'MATRIX'}
me = bpy.data.meshes.new("Empty"); obj = bpy.data.objects.new("Test", me); bpy.context.scene.collection.objects.link(obj)
mod = obj.modifiers.new("GN", 'NODES')
folder = os.path.dirname(os.path.abspath(__file__))
# Either in the repository or in the packaged Blender
paths = [os.path.join(folder, '..', '..', 'addon', 'gpu_nodes_helper', 'node_support.json'), os.path.join(folder, '..', 'portable', 'scripts', 'addons', 'gpu_nodes_helper', 'node_support.json')]
types = sorted(json.load(open(next(p for p in paths if os.path.exists(p)), encoding='utf-8')))
errors = []

class Tree:
    def __init__(self):
        t = self.t = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
        t.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry'); t.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        self.out = t.nodes.new("NodeGroupOutput"); self.cache = {}
    def node(self, idname, **kw):
        n = self.t.nodes.new(idname)
        for k, v in kw.items(): setattr(n, k, v)
        return n
    def link(self, a, b): return self.t.links.new(a, b)
    def geometry(self, kind):
        if kind in self.cache: return self.cache[kind]
        if kind == 'MESH':
            n = self.node("GeometryNodeMeshGrid"); n.inputs["Vertices X"].default_value = 71; n.inputs["Vertices Y"].default_value = 67; n.inputs["Size X"].default_value = 4; n.inputs["Size Y"].default_value = 5; r = n.outputs[0]
        elif kind == 'POINTS':
            n = self.node("GeometryNodePoints"); n.inputs["Count"].default_value = 5000
            v = self.node("FunctionNodeRandomValue", data_type='FLOAT_VECTOR'); self.link(v.outputs[0], n.inputs["Position"]); r = n.outputs[0]
        elif kind in ('CURVE', 'INSTANCES'):
            i = self.node("GeometryNodeInstanceOnPoints"); self.link(self.geometry('POINTS'), i.inputs["Points"])
            if kind == 'CURVE':
                l = self.node("GeometryNodeCurveArc"); l.inputs["Resolution"].default_value = 6; l.inputs["Radius"].default_value = 0.05; self.link(l.outputs[0], i.inputs["Instance"])
                ri = self.node("GeometryNodeRealizeInstances"); self.link(i.outputs[0], ri.inputs[0]); r = ri.outputs[0]
            else:
                self.link(self.node("GeometryNodeMeshCube").outputs[0], i.inputs["Instance"]); r = i.outputs[0]
        elif kind == 'SMALL_MESH': r = self.node("GeometryNodeMeshIcoSphere").outputs[0]
        elif kind == 'SMALL_CURVE':
            n = self.node("GeometryNodeCurvePrimitiveCircle"); n.inputs["Resolution"].default_value = 5; n.inputs["Radius"].default_value = 0.02; r = n.outputs[0]
        self.cache[kind] = r; return r
    def field(self, type_, k):
        nz = self.node("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 1.7 + k; nz.inputs["Detail"].default_value = 3
        if type_ == 'VALUE': return nz.outputs[0]
        if type_ == 'INT':
            m = self.node("ShaderNodeMath", operation='MULTIPLY'); self.link(nz.outputs[0], m.inputs[0]); m.inputs[1].default_value = 5; f = self.node("FunctionNodeFloatToInt"); self.link(m.outputs[0], f.inputs[0]); return f.outputs[0]
        if type_ == 'BOOLEAN':
            c = self.node("FunctionNodeCompare", operation='GREATER_THAN'); self.link(nz.outputs[0], c.inputs[0]); c.inputs[1].default_value = 0.5; return c.outputs[0]
        if type_ == 'VECTOR':
            m = self.node("ShaderNodeVectorMath", operation='SUBTRACT'); self.link(nz.outputs[1], m.inputs[0]); m.inputs[1].default_value = (0.5, 0.45, 0.4); return m.outputs[0]
        if type_ == 'RGBA': return nz.outputs[1]
        if type_ in ('ROTATION', 'MATRIX'):
            a = self.node("FunctionNodeAxisAngleToRotation"); a.inputs["Axis"].default_value = (0.3, 0.5, 0.8); self.link(nz.outputs[0], a.inputs["Angle"])
            if type_ == 'ROTATION': return a.outputs[0]
            c = self.node("FunctionNodeCombineTransform"); self.link(a.outputs[0], c.inputs["Rotation"]); self.link(nz.outputs[1], c.inputs["Translation"]); return c.outputs[0]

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
def evaluate(device):
    if HAS_GPU: prefs.geometry_nodes_gpu_statistics_reset(); prefs.geometry_nodes_device = device
    obj.update_tag(); dg = bpy.context.evaluated_depsgraph_get(); dg.update(); g = obj.evaluated_get(dg).evaluated_geometry()
    r = {"mesh": read_component(g.mesh), "points": read_component(g.pointcloud), "curves": read_component(g.curves)}
    ip = g.instances_pointcloud(); r["instances"] = read_component(ip)
    r["instances"].pop("position", None)  # Not a real attribute here, "instance_transform" is compared instead
    return r, json.loads(prefs.geometry_nodes_gpu_statistics) if HAS_GPU else None
def difference(a, b):
    out = []
    for c in a:
        if a[c].keys() != b[c].keys(): out.append(f"{c}: attributes {sorted(a[c].keys() ^ b[c].keys())}"); continue
        for name in a[c]:
            x, y = a[c][name], b[c][name]
            if x[:2] != y[:2] or x[2].shape != y[2].shape: out.append(f"{c}.{name}: {x[2].shape} {y[2].shape}"); continue
            if x[2].dtype == np.float32:
                with np.errstate(all='ignore'): e = np.abs(x[2].astype(float) - y[2]) / np.maximum(1, np.abs(x[2])); e[(x[2] == y[2]) | (np.isnan(x[2]) & np.isnan(y[2]))] = 0
                m = float(np.nanmax(e, initial=0)); k = int((e > 1e-4).any(1).sum())
                if k > max(2, len(e) // 2000): out.append(f"{c}.{name}: {k}/{len(e)} max {m:.2g}")
            else:
                k = int((x[2] != y[2]).any(1).sum())
                if k > max(2, len(x[2]) // 2000): out.append(f"{c}.{name}: {k}/{len(x[2])} differ")
    return out
def elements(r): return {c: next((len(v[2]) for v in r[c].values()), 0) for c in r if r[c]}

SKIP = {"GeometryNodeViewer", "GeometryNodeGroup", "GeometryNodeSimulationInput", "GeometryNodeSimulationOutput", "GeometryNodeBake", "GeometryNodeRepeatInput", "GeometryNodeRepeatOutput", "GeometryNodeForeachGeometryElementInput", "GeometryNodeForeachGeometryElementOutput"}
report = {}
for idname in types:
    if filters and not any(f.lower() in idname.lower() for f in filters): continue
    probe = bpy.data.node_groups.new("p", 'GeometryNodeTree')
    try: n = probe.nodes.new(idname)
    except Exception: bpy.data.node_groups.remove(probe); continue
    geo_in = [s.identifier for s in n.inputs if s.type == 'GEOMETRY']; geo_out = [s.identifier for s in n.outputs if s.type == 'GEOMETRY']
    fields = [(s.identifier, s.name, s.type) for s in n.inputs if s.type in SOCK and 'DIAMOND' in s.display_shape]
    bpy.data.node_groups.remove(probe)
    if idname in SKIP or not geo_out: continue
    entry = {"geometry_inputs": len(geo_in), "fields": [f[1] for f in fields], "tests": []}; report[idname] = entry
    if not fields: continue
    for kind in (('MESH', 'CURVE', 'POINTS', 'INSTANCES') if geo_in else (None,)):
        t = Tree(); n = t.node(idname)
        valid = True
        for k, s in enumerate([s for s in n.inputs if s.type == 'GEOMETRY']):
            l = t.link(t.geometry(kind if k == 0 else ('SMALL_CURVE' if 'curve' in s.name.lower() else 'SMALL_MESH')), s)
        for name, v in (("Voxel Size", 0.2), ("Density Max", 40.0), ("Density", 40.0), ("Distance Min", 0.05), ("Level", 1), ("Count", 1500)):
            s = n.inputs.get(name)
            if s is not None and hasattr(s, "default_value"):
                try: s.default_value = v
                except TypeError: pass
        for k, (ident, name, type_) in enumerate(fields):
            s = next(s for s in n.inputs if s.identifier == ident)
            if not s.enabled: continue
            if name == "Selection" and k > 3: continue
            t.link(t.field(type_, k), s)
        o = next((s for s in n.outputs if s.type == 'GEOMETRY' and s.enabled), None)
        if o is None: continue
        t.link(o, t.out.inputs[0]); mod.node_group = t.t
        try:
            a, _ = evaluate('CPU'); b, st = evaluate('GPU')
        except Exception as ex:
            print("ERR ", idname, kind, repr(ex)[:200]); errors.append(idname); mod.node_group = None; bpy.data.node_groups.remove(t.t); continue
        d = difference(a, b)
        used = bool(st and st["gpu"]["evaluations"]); fail = bool(st and st["failures"])
        ok = not d and not fail
        entry["tests"].append({"kind": kind, "ok": ok, "gpu": used, "gpu_evaluations": st and st["gpu"]["evaluations"], "cpu_evaluations": st and st["cpu"]["evaluations"], "unsupported": st and st["unsupported_functions"], "diff": d, "elements": elements(a)})
        print("ok  " if ok else "FAIL", f"{idname:45s} {str(kind):9s} gpu={st and st['gpu']['evaluations']} cpu={st and st['cpu']['evaluations']}", elements(a), (st and st["unsupported_functions"]) or "", *d[:3], flush=True)
        mod.node_group = None; bpy.data.node_groups.remove(t.t)
fails = [k for k, v in report.items() if any(not x["ok"] for x in v["tests"])]
with_gpu = [k for k, v in report.items() if any(x["gpu"] for x in v["tests"])]
print("TOTAL", len(report), "with fields", sum(1 for v in report.values() if v["fields"]), "used GPU", len(with_gpu), "failed", fails)
if json_path: json.dump(report, open(json_path, "w"), indent=1)
if fails or errors: sys.exit(1)
