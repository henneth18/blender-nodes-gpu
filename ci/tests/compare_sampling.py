# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare nodes that sample other geometries (and Blur Attribute) on the CPU and on the GPU."""
import bpy, gpu, sys, json, math, time, itertools
import numpy as np
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
filters = [a for a in argv if not a.startswith("--")]
json_path = argv[argv.index("--json") + 1] if "--json" in argv else None
if json_path: filters = [f for f in filters if f != json_path]
gpu.init()
prefs = bpy.context.preferences.system
print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get())
N = 20000
rng = np.random.default_rng(5)

def new_mesh_object(name, fn, *args, **kw):
    fn(*args, **kw); o = bpy.context.object; o.name = name; return o
target = new_mesh_object("Target", bpy.ops.mesh.primitive_monkey_add)
m = target.modifiers.new("Sub", 'SUBSURF'); m.levels = 2
bpy.ops.object.modifier_apply(modifier=m.name)
me = target.data
n = len(me.vertices); f = len(me.polygons); c = len(me.loops); e = len(me.edges)
print("target", n, "verts", f, "faces", c, "corners", e, "edges")
def add(me, name, type_, domain, count, prop="value", comps=1):
    a = me.attributes.new(name, type_, domain)
    if type_ == 'BOOLEAN': d = rng.random(count) < 0.5
    elif type_ in ('INT',): d = rng.integers(-1000, 1000, count).astype(np.int32)
    else: d = rng.random(count * comps).astype(np.float32)
    a.data.foreach_set(prop, d)
for dom, cnt in (('POINT', n), ('FACE', f), ('CORNER', c), ('EDGE', e)):
    s = dom[0].lower()
    add(me, "tf_" + s, 'FLOAT', dom, cnt); add(me, "tv_" + s, 'FLOAT_VECTOR', dom, cnt, "vector", 3)
    add(me, "tc_" + s, 'FLOAT_COLOR', dom, cnt, "color", 4); add(me, "ti_" + s, 'INT', dom, cnt); add(me, "tb_" + s, 'BOOLEAN', dom, cnt)
    add(me, "tbc_" + s, 'BYTE_COLOR', dom, cnt, "color", 4)

# grid as source, also used for blur
bpy.ops.mesh.primitive_grid_add(x_subdivisions=141, y_subdivisions=141, size=4)
src = bpy.context.object; src.name = "Source"
sm = src.data; sn = len(sm.vertices)
co = np.empty(sn * 3, np.float32); sm.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
co += rng.normal(0, 0.6, co.shape).astype(np.float32)
sm.vertices.foreach_set("co", co.ravel())
d = rng.normal(size=(sn, 3)).astype(np.float32); d[:50] = [0, 0, -1]; d[50:100] = [1, 0, 0]; d[100:110] = 0
a = sm.attributes.new("dir", 'FLOAT_VECTOR', 'POINT'); a.data.foreach_set("vector", d.ravel())
a = sm.attributes.new("len", 'FLOAT', 'POINT'); a.data.foreach_set("value", (rng.random(sn) * 4).astype(np.float32))
a = sm.attributes.new("w", 'FLOAT', 'POINT'); a.data.foreach_set("value", rng.random(sn).astype(np.float32))
a = sm.attributes.new("idx", 'INT', 'POINT'); a.data.foreach_set("value", rng.integers(-20, n + 20, sn).astype(np.int32))
a = sm.attributes.new("grp", 'INT', 'POINT'); a.data.foreach_set("value", rng.integers(0, 2, sn).astype(np.int32))
for t, p, k in (('FLOAT', "value", 1), ('FLOAT_VECTOR', "vector", 3), ('FLOAT_COLOR', "color", 4)):
    a = sm.attributes.new("val_" + t, t, 'POINT'); a.data.foreach_set(p, rng.random(sn * k).astype(np.float32))
print("source", sn)
COMP = {'FLOAT': ("value", 1), 'INT': ("value", 1), 'BOOLEAN': ("value", 1), 'FLOAT_VECTOR': ("vector", 3), 'FLOAT_COLOR': ("color", 4), 'BYTE_COLOR': ("color", 4)}
SOCK = {'VALUE': 'FLOAT', 'INT': 'INT', 'BOOLEAN': 'BOOLEAN', 'VECTOR': 'FLOAT_VECTOR', 'RGBA': 'FLOAT_COLOR'}
mod = src.modifiers.new("GN", 'NODES')

class T:
    def __init__(self, domain='POINT'):
        self.t = bpy.data.node_groups.new("Test", 'GeometryNodeTree'); t = self.t; self.domain = domain
        t.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        t.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        self.gi = t.nodes.new("NodeGroupInput"); self.go = t.nodes.new("NodeGroupOutput"); self.prev = self.gi.outputs[0]; self.outs = []
    def node(self, idname, **kw):
        x = self.t.nodes.new(idname)
        for k, v in kw.items(): setattr(x, k, v)
        return x
    def attr(self, name, dt):
        a = self.node("GeometryNodeInputNamedAttribute", data_type=dt); a.inputs["Name"].default_value = name
        return next(o for o in a.outputs if o.enabled and o.name == "Attribute")
    def target(self):
        o = self.node("GeometryNodeObjectInfo"); o.inputs["Object"].default_value = target
        return o.outputs["Geometry"]
    def link(self, a, b): self.t.links.new(a, b)
    def store(self, sock, dt=None):
        dt = dt or SOCK[sock.type]
        s = self.node("GeometryNodeStoreNamedAttribute", data_type=dt, domain=self.domain); name = f"out{len(self.outs)}"
        s.inputs["Name"].default_value = name
        self.link(self.prev, s.inputs["Geometry"]); self.link(sock, next(i for i in s.inputs if i.enabled and i.name == "Value"))
        self.prev = s.outputs[0]; self.outs.append((name, dt, sock.name)); return self
    def done(self): self.link(self.prev, self.go.inputs[0]); return self

def evaluate(device, outs):
    prefs.geometry_nodes_gpu_statistics_reset(); prefs.geometry_nodes_device = device
    src.update_tag(); dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    ev = src.evaluated_get(dg).data; res = []
    for name, dt, _ in outs:
        p, k = COMP[dt]; at = ev.attributes.get(name)
        if at is None: res.append(None); continue
        cnt = len(at.data); a = np.empty(cnt * k, bool if dt == 'BOOLEAN' else np.int32 if dt == 'INT' else np.float32)
        at.data.foreach_get(p, a); res.append(a.reshape(cnt, k).copy())
    return res, json.loads(prefs.geometry_nodes_gpu_statistics)

report = {}
STRICT = "--strict" in argv
def run(label, t, expect_gpu=True, tol=1e-5, allow=0):
    if STRICT: allow = 0
    if filters and not any(x.lower() in label.lower() for x in filters): bpy.data.node_groups.remove(t.t); return
    mod.node_group = t.done().t
    a, _ = evaluate('CPU', t.outs); b, st = evaluate('GPU', t.outs)
    bad = []
    for (name, dt, sname), x, y in zip(t.outs, a, b):
        if x is None or y is None: bad.append((sname, "missing")); continue
        if dt in ('BOOLEAN', 'INT'):
            k = int((x != y).any(1).sum()); i = int(np.argmax((x != y).any(1)))
            if k > allow: bad.append((sname, k, "of", len(x), i, x[i].tolist(), y[i].tolist()))
        else:
            with np.errstate(all='ignore'):
                er = np.abs(x.astype(np.float64) - y) / np.maximum(1, np.abs(x)); er[(x == y) | (np.isnan(x) & np.isnan(y))] = 0; er[np.isnan(er)] = np.inf
            k = int((er.max(1) > tol).sum()); i = int(np.argmax(er.max(1)))
            if k > allow: bad.append((sname, k, "of", len(x), "max err", float(er.max()), i, x[i].tolist(), y[i].tolist()))
    on_gpu = st["gpu"]["evaluations"] > 0 and st["failures"] == 0
    full = on_gpu and not st["unsupported_functions"]
    ok = not bad and (on_gpu if expect_gpu else True)
    report[label] = {"ok": ok, "gpu": on_gpu, "full": full, "bad": [str(x) for x in bad]}
    print(("ok  " if ok else "FAIL"), f"{label:60s} gpu={st['gpu']['evaluations']} cpu={st['cpu']['evaluations']}", st["unsupported_functions"] or "", *bad, flush=True)
    mod.node_group = None; bpy.data.node_groups.remove(t.t)

for el in ('POINTS', 'EDGES', 'FACES'):
    t = T(); p = t.node("GeometryNodeProximity", target_element=el); t.link(t.target(), p.inputs["Target"] if "Target" in p.inputs else p.inputs[0])
    for o in p.outputs: t.store(o)
    run("Geometry Proximity " + el, t)
t = T(); p = t.node("GeometryNodeProximity", target_element='FACES'); t.link(t.target(), p.inputs[0])
sid = p.inputs["Sample Group ID"]; t.link(t.attr("grp", 'INT'), sid)
for o in p.outputs: t.store(o)
run("Geometry Proximity sample group", t)
for dt, suffix in (('FLOAT', 'f'), ('INT', 'i'), ('FLOAT_VECTOR', 'v'), ('FLOAT_COLOR', 'c'), ('BOOLEAN', 'b')):
    for dom in ('p', 'f', 'c', 'e'):
        for mapping in ('Interpolated', 'Nearest'):
            t = T(); r = t.node("GeometryNodeRaycast", data_type=dt); t.link(t.target(), r.inputs["Target Geometry"])
            t.link(t.attr(f"t{suffix}_{dom}", dt), next(i for i in r.inputs if i.enabled and i.name == "Attribute"))
            r.inputs["Interpolation"].default_value = mapping
            t.link(t.attr("dir", 'FLOAT_VECTOR'), r.inputs["Ray Direction"]); t.link(t.attr("len", 'FLOAT'), r.inputs["Ray Length"])
            for o in r.outputs:
                if o.enabled: t.store(o)
            run(f"Raycast {dt} {dom} {mapping}", t, allow=3)
        t = T(); r = t.node("GeometryNodeSampleNearestSurface", data_type=dt); t.link(t.target(), r.inputs["Mesh"])
        t.link(t.attr(f"t{suffix}_{dom}", dt), next(i for i in r.inputs if i.enabled and i.name == "Value"))
        for o in r.outputs:
            if o.enabled: t.store(o)
        run(f"Sample Nearest Surface {dt} {dom}", t, allow=30)
for dom in ('POINT', 'EDGE', 'FACE', 'CORNER'):
    t = T(); r = t.node("GeometryNodeSampleNearest", domain=dom); t.link(t.target(), r.inputs["Geometry"]); t.store(r.outputs[0])
    run("Sample Nearest " + dom, t, allow=30)
for dt, suffix in (('FLOAT', 'f'), ('INT', 'i'), ('FLOAT_VECTOR', 'v'), ('FLOAT_COLOR', 'c'), ('BOOLEAN', 'b')):
    for dom, d in (('POINT', 'p'), ('FACE', 'f')):
        for clamp in (False, True):
            t = T(); r = t.node("GeometryNodeSampleIndex", data_type=dt, domain=dom, clamp=clamp); t.link(t.target(), r.inputs["Geometry"])
            t.link(t.attr(f"t{suffix}_{d}", dt), next(i for i in r.inputs if i.enabled and i.name == "Value"))
            t.link(t.attr("idx", 'INT'), r.inputs["Index"]); t.store(next(o for o in r.outputs if o.enabled))
            run(f"Sample Index {dt} {dom} clamp={clamp}", t)
for dt in ('FLOAT', 'FLOAT_VECTOR', 'FLOAT_COLOR'):
    for dom in ('POINT', 'EDGE', 'FACE'):
        for it in (1, 2, 25):
            t = T(dom); r = t.node("GeometryNodeBlurAttribute", data_type=dt); r.inputs["Iterations"].default_value = it
            t.link(t.attr("val_" + dt, dt), next(i for i in r.inputs if i.enabled and i.name == "Value")); t.link(t.attr("w", 'FLOAT'), r.inputs["Weight"])
            t.store(next(o for o in r.outputs if o.enabled)); run(f"Blur Attribute {dt} {dom} x{it}", t, tol=3e-5)

# --- Sample UV Surface
UVN = "UVMap"
def uv_tree(dt, attr, uv_source="len"):
    t = T(); r = t.node("GeometryNodeSampleUVSurface", data_type=dt); t.link(t.target(), r.inputs["Mesh"])
    t.link(t.attr(UVN, 'FLOAT_VECTOR'), next(i for i in r.inputs if i.enabled and i.name in ("Source UV Map", "UV Map")))
    wn = t.node("ShaderNodeTexWhiteNoise", noise_dimensions='1D'); ix = t.node("GeometryNodeInputIndex"); t.link(ix.outputs[0], wn.inputs["W"])
    t.link(wn.outputs["Color"], r.inputs["Sample UV"])
    t.link(t.attr(attr, dt), next(i for i in r.inputs if i.enabled and i.name == "Value"))
    for o in r.outputs:
        if o.enabled: t.store(o)
    return t
for dt, suffix in (('FLOAT', 'f'), ('INT', 'i'), ('FLOAT_VECTOR', 'v'), ('FLOAT_COLOR', 'c'), ('BOOLEAN', 'b')):
    for dom in ('p', 'f', 'c', 'e'):
        # A pixel may be on the edge of two triangles whose order is random
        run(f"Sample UV Surface {dt} {dom}", uv_tree(dt, f"t{suffix}_{dom}"), allow=20, tol=2e-5)

# --- Sample Curve
crv = bpy.data.curves.new("Curves", 'CURVE'); crv.dimensions = '3D'; crv.resolution_u = 12
def spline(kind, cyclic, count, seed):
    r = np.random.default_rng(seed); sp = crv.splines.new(kind)
    if kind == 'BEZIER':
        sp.bezier_points.add(count - 1)
        for bp in sp.bezier_points:
            bp.co = r.normal(0, 1, 3); bp.handle_left_type = bp.handle_right_type = 'AUTO'; bp.tilt = r.random()
    else:
        sp.points.add(count - 1)
        for q in sp.points: q.co = (*r.normal(0, 1, 3), 1.0); q.tilt = r.random()
        if kind == 'NURBS': sp.order_u = 4; sp.use_endpoint_u = True
    sp.use_cyclic_u = cyclic
spline('BEZIER', False, 5, 1); spline('POLY', True, 7, 2); spline('NURBS', False, 9, 3); spline('POLY', False, 1, 4); spline('BEZIER', True, 4, 5); spline('POLY', False, 300, 6)
cobj = bpy.data.objects.new("CurveObj", crv); bpy.context.scene.collection.objects.link(cobj)
crv1 = bpy.data.curves.new("Curve1", 'CURVE'); crv1.dimensions = '3D'; tmp = crv; crv = crv1; spline('BEZIER', False, 6, 9); crv = tmp
cobj1 = bpy.data.objects.new("CurveObj1", crv1); bpy.context.scene.collection.objects.link(cobj1)
CONV = {'FLOAT': lambda t: t.node("ShaderNodeTexNoise").outputs[0], 'FLOAT_VECTOR': lambda t: t.node("GeometryNodeInputPosition").outputs[0],
        'INT': lambda t: t.node("GeometryNodeInputIndex").outputs[0]}
def curve_tree(cobj, dt, mode, all_curves, outputs=None):
    t = T(); r = t.node("GeometryNodeSampleCurve", data_type=dt, mode=mode, use_all_curves=all_curves)
    o = t.node("GeometryNodeObjectInfo"); o.inputs["Object"].default_value = cobj; t.link(o.outputs["Geometry"], r.inputs["Curves"])
    val = next(i for i in r.inputs if i.enabled and i.name == "Value")
    if dt in CONV: t.link(CONV[dt](t), val)
    elif dt == 'FLOAT_COLOR': t.link(t.node("ShaderNodeTexNoise").outputs["Color"], val)
    elif dt == 'BOOLEAN':
        c = t.node("FunctionNodeRandomValue", data_type='BOOLEAN'); t.link(next(o for o in c.outputs if o.enabled), val)
    elif dt == 'QUATERNION':
        c = t.node("FunctionNodeAxisAngleToRotation"); x = t.node("GeometryNodeInputIndex"); t.link(x.outputs[0], c.inputs["Angle"]); c.inputs["Axis"].default_value = (0.3, 0.5, 0.7); t.link(c.outputs[0], val)
    t.link(t.attr("len", 'FLOAT'), next(i for i in r.inputs if i.enabled and i.name in ("Factor", "Length")))
    ci = next((i for i in r.inputs if i.enabled and i.name == "Curve Index"), None)
    if ci is not None and not all_curves:
        m = t.node("FunctionNodeIntegerMath", operation='FLOORED_MODULO'); t.link(t.attr("idx", 'INT'), m.inputs[0]); m.inputs[1].default_value = 8
        s = t.node("FunctionNodeIntegerMath", operation='SUBTRACT'); t.link(m.outputs[0], s.inputs[0]); s.inputs[1].default_value = 1; t.link(s.outputs[0], ci)
    for o in r.outputs:
        if o.enabled and (outputs is None or o.name in outputs):
            if o.type == 'ROTATION':
                v = t.node("FunctionNodeRotateVector"); v.inputs["Vector"].default_value = (1, 2, 3); t.link(o, v.inputs["Rotation"]); t.store(v.outputs[0])
            else: t.store(o)
    return t
for dt in ('FLOAT', 'INT', 'FLOAT_VECTOR', 'FLOAT_COLOR', 'BOOLEAN', 'QUATERNION'):
    for mode in ('FACTOR', 'LENGTH'):
        for all_curves in (False, True):
            run(f"Sample Curve {dt} {mode} all={all_curves}", curve_tree(cobj, dt, mode, all_curves), allow=5 if dt in ('INT', 'BOOLEAN') else 0, tol=1e-4)
        run(f"Sample Curve one spline {dt} {mode}", curve_tree(cobj1, dt, mode, False), allow=5 if dt in ('INT', 'BOOLEAN') else 0, tol=1e-4)
run("Sample Curve only position", curve_tree(cobj, 'FLOAT', 'LENGTH', False, {"Position"}), tol=1e-4)

# --- Image Texture
def make_image(name, w, h, is_float, alpha_mode, data):
    im = bpy.data.images.new(name, w, h, alpha=True, float_buffer=is_float, is_data=data)
    im.pixels.foreach_set(rng.random(w * h * 4).astype(np.float32)); im.alpha_mode = alpha_mode; im.update(); return im
images = [make_image("byte", 37, 21, False, 'STRAIGHT', False), make_image("float", 16, 64, True, 'PREMUL', False),
          make_image("data", 9, 9, True, 'STRAIGHT', True), make_image("ignore", 20, 30, False, 'NONE', False)]
for im in images:
    for interp in ('Linear', 'Closest', 'Cubic'):
        for ext in ('REPEAT', 'EXTEND', 'CLIP', 'MIRROR'):
            t = T(); r = t.node("GeometryNodeImageTexture", interpolation=interp, extension=ext); r.inputs["Image"].default_value = im
            t.link(t.attr("dir", 'FLOAT_VECTOR'), r.inputs["Vector"]); t.store(r.outputs["Color"]); t.store(r.outputs["Alpha"])
            run(f"Image Texture {im.name} {interp} {ext}", t, tol=3e-5, allow=3 if interp == 'Closest' else 0)

# --- Lists
if hasattr(bpy.types, "GeometryNodeListGetItem"):
    for dt in ('FLOAT', 'INT', 'VECTOR', 'RGBA', 'BOOLEAN'):
        try:
            t = T(); l = t.node("GeometryNodeFieldToList"); g = t.node("GeometryNodeListGetItem")
            if hasattr(l, "list_items"): l.list_items.clear(); l.list_items.new(dt, "Value")
            for x in (l, g):
                for a in ("data_type", "socket_type"):
                    if hasattr(x, a): setattr(x, a, dt)
            l.inputs["Count"].default_value = 500
            v = next(i for i in l.inputs if i.enabled and i.name == "Value"); t.link(t.node("GeometryNodeInputIndex").outputs[0], v)
            t.link(l.outputs[0], g.inputs["List"]); t.link(t.attr("idx", 'INT'), g.inputs["Index"]); t.store(g.outputs[0])
            run(f"Get List Item {dt}", t)
        except Exception as ex: print("skipped list", dt, repr(ex)[:150])

# --- Volume grids
def sample_grid(t, grid, dt, pos_scale=0.45):
    r = t.node("GeometryNodeSampleGrid", data_type=dt); t.link(grid, next(i for i in r.inputs if i.enabled and i.name == "Grid"))
    p = t.node("GeometryNodeInputPosition"); m = t.node("ShaderNodeVectorMath", operation='SCALE'); t.link(p.outputs[0], m.inputs[0]); m.inputs["Scale"].default_value = pos_scale
    t.link(m.outputs[0], next(i for i in r.inputs if i.name == "Position")); return r.outputs[0]
try:
    for res in (20, 90):
        for dt, sock in (('FLOAT', 0), ('VECTOR', 1), ('INT', 0), ('BOOLEAN', 0)):
            t = T(); c = t.node("GeometryNodeCubeGridTopology"); c.inputs["Bounds Min"].default_value = (-1, -1, -1); c.inputs["Bounds Max"].default_value = (1, 1, 1)
            for ax in "XYZ": c.inputs["Resolution " + ax].default_value = res
            f = t.node("GeometryNodeFieldToGrid"); f.grid_items.clear() if hasattr(f, "grid_items") else None
            items = getattr(f, "grid_items", None)
            if items is not None: items.new(dt, "Value")
            t.link(c.outputs[0], f.inputs["Topology"])
            nz = t.node("ShaderNodeTexNoise"); nz.inputs["Detail"].default_value = 4; src_sock = nz.outputs[sock]
            if dt == 'INT':
                mm = t.node("ShaderNodeMath", operation='MULTIPLY'); t.link(src_sock, mm.inputs[0]); mm.inputs[1].default_value = 100; src_sock = mm.outputs[0]
            if dt == 'BOOLEAN':
                mm = t.node("FunctionNodeCompare", operation='GREATER_THAN'); t.link(src_sock, mm.inputs[0]); mm.inputs[1].default_value = 0.5; src_sock = mm.outputs[0]
            inp = next(i for i in f.inputs if i.name == "Value" and i.enabled); t.link(src_sock, inp)
            out = next(o for o in f.outputs if o.name == "Value" and o.enabled)
            t.store(sample_grid(t, out, dt), {'FLOAT': 'FLOAT', 'VECTOR': 'FLOAT_VECTOR', 'INT': 'INT', 'BOOLEAN': 'BOOLEAN'}[dt])
            run(f"Field to Grid {dt} {res}", t, expect_gpu=res > 30, allow=5)
    t = T(); v = t.node("GeometryNodeVolumeCube")
    for ax in "XYZ": v.inputs["Resolution " + ax].default_value = 64
    nz = t.node("ShaderNodeTexNoise"); t.link(nz.outputs[0], v.inputs["Density"]); g = t.node("GeometryNodeGetNamedGrid", data_type='FLOAT'); g.inputs["Name"].default_value = "density"
    t.link(v.outputs[0], g.inputs[0]); t.store(sample_grid(t, next(o for o in g.outputs if o.enabled and o.name == "Grid"), 'FLOAT'), 'FLOAT'); run("Volume Cube 64", t)
except Exception as ex:
    import traceback; traceback.print_exc(); print("volume tests stopped", repr(ex)[:200])

# --- One function in the middle has to run on the CPU
def split_tree(domain='POINT'):
    t = T(domain); nz = t.node("ShaderNodeTexNoise"); nz.inputs["Detail"].default_value = 3
    s = t.node("GeometryNodeSampleNearestSurface", data_type='QUATERNION'); t.link(t.target(), s.inputs["Mesh"])
    c = t.node("FunctionNodeAxisAngleToRotation"); c.inputs["Axis"].default_value = (0.3, 0.5, 0.7); t.link(t.attr("tf_p", 'FLOAT'), c.inputs["Angle"])
    t.link(c.outputs[0], next(i for i in s.inputs if i.enabled and i.name == "Value")); t.link(nz.outputs[1], s.inputs["Sample Position"])
    v = t.node("FunctionNodeRotateVector"); t.link(nz.outputs[1], v.inputs["Vector"]); t.link(next(o for o in s.outputs if o.enabled and o.type == 'ROTATION'), v.inputs["Rotation"])
    n2 = t.node("ShaderNodeTexNoise"); t.link(v.outputs[0], n2.inputs["Vector"]); t.store(n2.outputs[0]); t.store(v.outputs[0]); t.store(nz.outputs[0])
    return t
for dom in ('POINT', 'FACE'):
    run("Split " + dom, split_tree(dom), tol=1e-4, allow=30)
fails = [k for k, v in report.items() if not v["ok"]]
print("TOTAL", len(report), "failed", len(fails), fails[:20])
if json_path: json.dump(report, open(json_path, "w"), indent=1)
if fails: sys.exit(1)
