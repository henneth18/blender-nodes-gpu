# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the result of every per-element node on the CPU and on the GPU.

blender -b --factory-startup [--gpu-backend vulkan] -P compare_nodes.py -- [node filter] [--json out.json]
"""
import bpy, gpu, sys, json, itertools, math, time, random
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TOLERANCE = float(argv[argv.index("--tolerance") + 1]) if "--tolerance" in argv else 1e-5
json_path = argv[argv.index("--json") + 1] if "--json" in argv else None
exclude = argv[argv.index("--exclude") + 1] if "--exclude" in argv else None
filters = [a for i, a in enumerate(argv) if not a.startswith("--") and not (i and argv[i - 1] in ("--json", "--tolerance", "--exclude"))]

gpu.init()
prefs = bpy.context.preferences.system
print("GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), "|", gpu.platform.version_get())

NODES = """FunctionNodeAlignEulerToVector FunctionNodeAlignRotationToVector FunctionNodeAxesToRotation
FunctionNodeAxisAngleToRotation FunctionNodeBitMath FunctionNodeBooleanMath FunctionNodeCombineColor
FunctionNodeCombineMatrix FunctionNodeCombineTransform FunctionNodeCompare FunctionNodeEulerToRotation
FunctionNodeFloatToInt FunctionNodeHashValue FunctionNodeIntegerMath FunctionNodeInvertMatrix
FunctionNodeInvertRotation FunctionNodeMatrixDeterminant FunctionNodeMatrixMultiply FunctionNodeMatrixSVD
FunctionNodeProjectPoint FunctionNodeQuaternionToRotation FunctionNodeRandomValue FunctionNodeRotateEuler
FunctionNodeRotateRotation FunctionNodeRotateVector FunctionNodeRotationToAxisAngle FunctionNodeRotationToEuler
FunctionNodeRotationToQuaternion FunctionNodeSeparateColor FunctionNodeSeparateMatrix FunctionNodeSeparateTransform
FunctionNodeTransformDirection FunctionNodeTransformPoint FunctionNodeTransposeMatrix
GeometryNodeSwitch GeometryNodeIndexSwitch GeometryNodeMenuSwitch
ShaderNodeBlackbody ShaderNodeClamp ShaderNodeCombineXYZ ShaderNodeSeparateXYZ ShaderNodeFloatCurve
ShaderNodeRGBCurve ShaderNodeVectorCurve ShaderNodeGamma ShaderNodeMapRange ShaderNodeMath ShaderNodeVectorMath
ShaderNodeMix ShaderNodeMixRGB ShaderNodeValToRGB ShaderNodeVectorRotate ShaderNodeRadialTiling
ShaderNodeTexBrick ShaderNodeTexChecker ShaderNodeTexGabor ShaderNodeTexGradient ShaderNodeTexMagic
ShaderNodeTexNoise ShaderNodeTexVoronoi ShaderNodeTexWave ShaderNodeTexWhiteNoise
NodeImplicitConversion""".split()

N = 4096
MAX_WRONG_SHARE = 0.002  # A few elements can be different, e.g. when a rounding difference changes the result of a comparison
rng = np.random.default_rng(1234)

SPECIAL = np.array([0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 2.0, -2.0, 1.5, -1.5, 0.25, 3.0, 10.0, -10.0, 1e-6, -1e-6, 100.0, 1e4, -1e4, 0.999999], dtype=np.float32)

MODERATE = "--moderate" in argv  # Values that are typical in real files
def floats(n, k):
    if MODERATE:
        lo, hi = [(0.0, 1.0), (0.5, 6.0), (0.0, 1.0), (-2.0, 2.0), (0.1, 2.0)][k % 5]
        return rng.uniform(lo, hi, n).astype(np.float32)
    a = rng.normal(0, [1.0, 3.0, 0.3, 10.0][k % 4], n).astype(np.float32)
    m = len(SPECIAL) ** 2
    if k % 2 == 0:
        a[:m] = np.tile(SPECIAL, len(SPECIAL))
    else:
        a[:m] = np.repeat(SPECIAL, len(SPECIAL))
    return a

mesh = bpy.data.meshes.new("Data")
mesh.vertices.add(N)
mesh.vertices.foreach_set("co", rng.normal(0, 2, N * 3).astype(np.float32))
def add(name, type_, data, prop="value"):
    at = mesh.attributes.new(name, type_, 'POINT')
    at.data.foreach_set(prop, np.ascontiguousarray(data).ravel())
for k in range(16):
    add(f"f{k}", 'FLOAT', floats(N, k))
for k in range(6):
    v = np.stack([floats(N, k), rng.normal(0, 2, N).astype(np.float32), rng.normal(0, 2, N).astype(np.float32)], 1)
    if not MODERATE:
        v[-64:] = 0.0
        v[-128:-64, 1:] = 0.0
    if k % 2: v[:64] = v[64:128]
    add(f"v{k}", 'FLOAT_VECTOR', v, "vector")
for k in range(4):
    c = rng.random((N, 4)).astype(np.float32)
    c[:256] = c[:256] * 3 - 1
    c[256:320, :3] = c[256:320, :1]
    c[320:330] = 0
    c[330:340] = 1
    add(f"c{k}", 'FLOAT_COLOR', c, "color")
    add(f"bc{k}", 'BYTE_COLOR', np.clip(c, 0, 1), "color")
    i = rng.integers(-1000, 1000, N).astype(np.int32)
    i[:400] = (np.tile(np.arange(-10, 10), 20) if k % 2 == 0 else np.repeat(np.arange(-10, 10), 20))
    add(f"i{k}", 'INT', i)
    add(f"b{k}", 'BOOLEAN', rng.random(N) < 0.5)
    q = rng.normal(size=(N, 4)).astype(np.float32)
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    q[:8] = [1, 0, 0, 0]
    q[8:12] = [[0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1], [-1, 0, 0, 0]]
    add(f"r{k}", 'QUATERNION', q)
    m = rng.normal(size=(N, 4, 4)).astype(np.float32)
    m[N // 2:, :, 3] = [0, 0, 0, 1]
    # flatten: attribute API is row major
    ang = rng.random(N // 4) * 6
    R = np.zeros((N // 4, 4, 4), np.float32); R[:, 0, 0] = np.cos(ang); R[:, 0, 1] = np.sin(ang); R[:, 1, 0] = -np.sin(ang); R[:, 1, 1] = np.cos(ang); R[:, 2, 2] = 1.5; R[:, 3, 3] = 1; R[:, 3, :3] = 2.0
    m[-(N // 4):] = R
    m[:4] = np.eye(4)
    m[4:8] = 0
    add(f"m{k}", 'FLOAT4X4', m.transpose(0, 2, 1))
obj = bpy.data.objects.new("Data", mesh)
bpy.context.scene.collection.objects.link(obj)

SOCKET_ATTR = {'VALUE': ('f', 'FLOAT'), 'INT': ('i', 'INT'), 'BOOLEAN': ('b', 'BOOLEAN'), 'VECTOR': ('v', 'FLOAT_VECTOR'),
               'RGBA': ('c', 'FLOAT_COLOR'), 'ROTATION': ('r', 'QUATERNION'), 'MATRIX': ('m', 'FLOAT4X4')}
COMPONENTS = {'FLOAT': ("value", 1), 'INT': ("value", 1), 'BOOLEAN': ("value", 1), 'FLOAT_VECTOR': ("vector", 3), 'FLOAT_COLOR': ("color", 4), 'QUATERNION': ("value", 4), 'FLOAT4X4': ("value", 16)}

base_props = set(p.identifier for p in bpy.types.Node.bl_rna.properties)
SKIP_PROPS = {"mapping", "texture_mapping", "color_mapping", "color_ramp", "active_index", "active_item", "enum_items", "parent"}

def variants(idname):
    """Yield dicts with property values."""
    tree = bpy.data.node_groups.new("tmp", 'GeometryNodeTree')
    node = tree.nodes.new(idname)
    enums = []; bools = []; ints = []
    for p in node.bl_rna.properties:
        if p.identifier in base_props or p.identifier in SKIP_PROPS or p.is_readonly:
            continue
        if p.type == 'ENUM' and not p.is_enum_flag:
            enums.append(p.identifier)
        elif p.type == 'BOOLEAN':
            bools.append(p.identifier)
        elif p.type == 'INT':
            ints.append((p.identifier, p))
    items = {}
    for e in enums:
        vals = [i.identifier for i in node.bl_rna.properties[e].enum_items]
        # dynamic items: find out what is accepted
        items[e] = vals
    result = []
    names = enums + bools
    lists = [items[e] for e in enums] + [[False, True]] * len(bools)
    seen = set()
    for combo in itertools.product(*lists):
        ok = True
        for name, v in zip(names, combo):
            try:
                setattr(node, name, v)
            except TypeError:
                ok = False; break
        if not ok:
            continue
        actual = tuple(getattr(node, n) for n in names)
        if actual in seen:
            continue
        seen.add(actual)
        # skip settings that don't have an influence
        d = dict(zip(names, actual))
        if idname == 'FunctionNodeCompare' and d['data_type'] != 'VECTOR' and d['mode'] != 'ELEMENT':
            continue
        if idname == 'FunctionNodeCompare' and d['data_type'] == 'STRING':
            continue
        if idname == 'ShaderNodeMix':
            if d['data_type'] != 'RGBA' and (d['blend_type'] != 'MIX' or d['clamp_result']): continue
            if d['data_type'] != 'VECTOR' and d['factor_mode'] != 'UNIFORM': continue
        if idname == 'ShaderNodeTexWave':
            if d['wave_type'] == 'BANDS' and d['rings_direction'] != 'X': continue
            if d['wave_type'] == 'RINGS' and d['bands_direction'] != 'X': continue
        if idname == 'ShaderNodeTexVoronoi':
            if d['feature'] in {'DISTANCE_TO_EDGE', 'N_SPHERE_RADIUS'} and d['distance'] != 'EUCLIDEAN': continue
        result.append(d)
    if idname == 'ShaderNodeTexMagic':
        result = [dict(turbulence_depth=k) for k in range(11)]
    bpy.data.node_groups.remove(tree)
    return result or [{}]

def setup_curves(node):
    if hasattr(node, "mapping") and hasattr(node.mapping, "curves"):
        for k, c in enumerate(node.mapping.curves):
            c.points[0].location = (-0.3 * k, 0.1 * k) if node.bl_idname != 'ShaderNodeFloatCurve' else (0.1, 0.2)
            c.points.new(0.4, 0.7 - 0.1 * k)
        node.mapping.update()
    if hasattr(node, "color_ramp"):
        r = node.color_ramp
        r.elements[0].position = 0.1
        r.elements[0].color = (0.9, 0.2, 0.1, 0.5)
        r.elements[1].color = (0.1, 0.3, 0.8, 1.0)
        e = r.elements.new(0.45); e.color = (0.2, 0.9, 0.3, 0.7)
        e = r.elements.new(0.7); e.color = (0.8, 0.1, 0.9, 0.2)

RAMP_VARIANTS = [dict(interpolation=i, color_mode='RGB') for i in ('EASE', 'CARDINAL', 'LINEAR', 'B_SPLINE', 'CONSTANT')] + \
                [dict(color_mode=m, hue_interpolation=h) for m in ('HSV', 'HSL') for h in ('NEAR', 'FAR', 'CW', 'CCW')]

def build(idname, settings, single_inputs=()):
    tree = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
    tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    gi = tree.nodes.new("NodeGroupInput"); go = tree.nodes.new("NodeGroupOutput")
    node = tree.nodes.new(idname)
    ramp = {}
    for k, v in settings.items():
        if k in ("interpolation", "color_mode", "hue_interpolation") and hasattr(node, "color_ramp"):
            ramp[k] = v
        else:
            setattr(node, k, v)
    setup_curves(node)
    for k, v in ramp.items():
        setattr(node.color_ramp, k, v)
    if idname == 'GeometryNodeIndexSwitch':
        node.index_switch_items.new()
    if idname == 'GeometryNodeMenuSwitch':
        node.enum_items.new("Third")
    counters = {}
    menu = None
    for s in node.inputs:
        if not s.enabled or s.is_unavailable or s.type not in SOCKET_ATTR:
            if s.type == 'MENU' and s.enabled: menu = s
            continue
        prefix, dt = SOCKET_ATTR[s.type]
        k = counters.get(s.type, 0); counters[s.type] = k + 1
        if s.identifier in single_inputs:
            continue
        a = tree.nodes.new("GeometryNodeInputNamedAttribute")
        a.data_type = dt
        limit = {'f': 16, 'v': 6}.get(prefix, 4)
        a.inputs["Name"].default_value = f"{prefix}{k % limit}"
        out = next(o for o in a.outputs if o.enabled and o.name == "Attribute")
        tree.links.new(out, s)
    if menu is not None:
        # select the menu item with an index
        sw = tree.nodes.new("GeometryNodeIndexSwitch")
        sw.data_type = 'MENU'
        while len(sw.index_switch_items) < 3: sw.index_switch_items.new()
        tree.links.new(sw.outputs[0], menu)
        for k, name in enumerate(["A", "B", "Third"]):
            try: sw.inputs[1 + k].default_value = name
            except Exception as e: print("menu", e)
        im = tree.nodes.new("FunctionNodeIntegerMath"); im.operation = 'FLOORED_MODULO'
        ix = tree.nodes.new("GeometryNodeInputIndex")
        tree.links.new(ix.outputs[0], im.inputs[0]); im.inputs[1].default_value = 3
        tree.links.new(im.outputs[0], sw.inputs[0])
    prev = gi.outputs[0]
    outs = []
    for k, s in enumerate(node.outputs):
        if not s.enabled or s.is_unavailable or s.type not in SOCKET_ATTR:
            continue
        dt = SOCKET_ATTR[s.type][1]
        st = tree.nodes.new("GeometryNodeStoreNamedAttribute")
        st.data_type = dt; st.domain = 'POINT'
        st.inputs["Name"].default_value = f"out{k}"
        val = next(i for i in st.inputs if i.enabled and i.name == "Value")
        tree.links.new(prev, st.inputs["Geometry"]); tree.links.new(s, val)
        prev = st.outputs[0]
        outs.append((f"out{k}", dt, s.name))
    tree.links.new(prev, go.inputs[0])
    return tree, outs

def evaluate(device, outs):
    prefs.geometry_nodes_gpu_statistics_reset()
    prefs.geometry_nodes_device = device
    obj.update_tag()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = obj.evaluated_get(dg).data
    res = []
    for name, dt, _ in outs:
        prop, comps = COMPONENTS[dt]
        at = ev.attributes.get(name)
        if at is None:
            res.append(None); continue
        a = np.empty(N * comps, dtype=bool if dt == 'BOOLEAN' else (np.int32 if dt == 'INT' else np.float32))
        at.data.foreach_get(prop, a)
        res.append(a.reshape(N, comps).copy())
    return res, json.loads(prefs.geometry_nodes_gpu_statistics)

wrong = []  # Results that are more than a rounding difference

def check_share(share, label):
    # Every step of the Magic Texture amplifies the rounding differences of the previous step
    limit = 0.1 if label and label[0] == 'ShaderNodeTexMagic' else MAX_WRONG_SHARE
    if share > limit: wrong.append((label, "%.2f%%" % (share * 100)))

def compose_svd(results):
    """The vectors are not unique when some singular values are the same, so compare U * S * V^T instead."""
    u, s, v = results
    u, v = (m.reshape(-1, 4, 4)[:, :3, :3].transpose(0, 2, 1) for m in (u, v))
    return [np.einsum('nij,nj,nkj->nik', u, s, v).astype(np.float32).reshape(-1, 9), s]

def compare(a, b, dt, label=""):
    """Return (number of different elements, largest error, index)."""
    if dt in ('BOOLEAN', 'INT'):
        d = (a != b).any(axis=1)
        if not d.any(): return 0, 0.0, -1
        check_share(d.mean(), label)
        i = int(np.argmax(np.abs(a.astype(np.int64) - b.astype(np.int64)).max(axis=1)))
        return int(d.sum()), float(np.abs(a.astype(np.int64) - b.astype(np.int64)).max()), i
    if dt == 'QUATERNION':
        # q and -q are the same rotation, but report it anyway if the sign differs
        pass
    with np.errstate(all='ignore'):
        both_nan = np.isnan(a) & np.isnan(b)
        same = (a == b) | both_nan
        scale = np.maximum(1.0, np.maximum(np.abs(a), np.abs(b)))
        err = np.where(same, 0.0, np.abs(a.astype(np.float64) - b.astype(np.float64)) / scale)
        err = np.where(np.isnan(err), np.inf, err)
        # The exact value does not matter when the result on the CPU is not usable either
        err[~np.isfinite(a)] = 0.0
    e = err.max(axis=1)
    # Huge values come from a division by almost zero, so they consist of nothing but rounding errors
    check_share(((e > 0.01) & (np.abs(a).max(axis=1) < 1e5)).mean(), label)
    return int((e > TOLERANCE).sum()), float(e.max()), int(np.argmax(e))

results = {}
mod = obj.modifiers.new("GN", 'NODES')
t0 = time.time()
total = bad = cpu_only = 0
for idname in NODES:
    if filters and not any(f.lower() in idname.lower() for f in filters):
        continue
    if exclude and exclude in idname:
        continue
    vs = RAMP_VARIANTS if idname == 'ShaderNodeValToRGB' else variants(idname)
    rec = {"variants": 0, "gpu": 0, "unsupported": {}, "different": [], "max_error": 0.0}
    for d in vs:
        try:
            tree, outs = build(idname, d)
        except Exception as e:
            print("SKIP", idname, d, repr(e)); continue
        if not outs:
            bpy.data.node_groups.remove(tree); continue
        mod.node_group = tree
        cpu, _ = evaluate('CPU', outs)
        gp, st = evaluate('GPU', outs)
        total += 1; rec["variants"] += 1
        on_gpu = st["gpu"]["evaluations"] > 0 and not st["unsupported_functions"] and st["failures"] == 0 and st["cpu"]["evaluations"] == 0
        if on_gpu:
            rec["gpu"] += 1
        else:
            cpu_only += 1
            rec.setdefault("not_on_gpu", []).append({"settings": {k: str(v) for k, v in d.items()}, "gpu": st["gpu"]["evaluations"], "cpu": st["cpu"]["evaluations"], "unsupported": st["unsupported_functions"], "failures": st["failures"]})
            for k, v in st["unsupported_functions"].items():
                rec["unsupported"][k] = rec["unsupported"].get(k, 0) + v
            if st["failures"]:
                print("FAILURE", idname, d, st); wrong.append((idname, d, "failure"))
        if idname == 'FunctionNodeMatrixSVD':
            assert [o[2] for o in outs] == ["U", "S", "V"]
            cpu, gp = compose_svd(cpu), compose_svd(gp)
            outs = [("product", 'FLOAT4X4', "Product"), outs[1]]
        for (name, dt, sname), a, b in zip(outs, cpu, gp):
            if a is None or b is None:
                print("MISSING", idname, d, sname, a is None, b is None); continue
            n, e, i = compare(a, b, dt, (idname, {k: str(v) for k, v in d.items()}, sname))
            rec["max_error"] = max(rec["max_error"], e if math.isfinite(e) else 1e30)
            if n:
                bad += 1
                rec["different"].append({"settings": {k: str(v) for k, v in d.items()}, "output": sname, "count": n, "error": e, "index": i,
                                         "cpu": [float(x) for x in a[i]], "gpu": [float(x) for x in b[i]]})
        mod.node_group = None
        bpy.data.node_groups.remove(tree)
    results[idname] = rec
    print(f"{idname:36s} variants {rec['variants']:4d}  on GPU {rec['gpu']:4d}  different {len(rec['different']):4d}  max error {rec['max_error']:.2e}", rec["unsupported"] or "", flush=True)
    for x in rec.get("not_on_gpu", [])[:15]: print("      not on GPU:", x)
    for x in rec["different"][:4]:
        print("     ", x["settings"], x["output"], "count", x["count"], "err", "%.3g" % x["error"], "i", x["index"], "cpu", ["%.7g" % v for v in x["cpu"][:4]], "gpu", ["%.7g" % v for v in x["gpu"][:4]])
# --- Implicit conversions between all types
if not filters or any(f in "Conversion" for f in filters):
    pairs = 0
    for a_type, (a_prefix, a_dt) in SOCKET_ATTR.items():
        for b_type, (_, b_dt) in SOCKET_ATTR.items():
            for byte in ((False, True) if a_dt == 'FLOAT_COLOR' else (False,)):
                if a_type == b_type and not byte: continue
                tree = bpy.data.node_groups.new("Test", 'GeometryNodeTree')
                tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry'); tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
                gi = tree.nodes.new("NodeGroupInput"); go = tree.nodes.new("NodeGroupOutput")
                at = tree.nodes.new("GeometryNodeInputNamedAttribute"); at.data_type = a_dt; at.inputs["Name"].default_value = ("bc" if byte else a_prefix) + "1"
                st_ = tree.nodes.new("GeometryNodeStoreNamedAttribute"); st_.data_type = b_dt; st_.domain = 'POINT'; st_.inputs["Name"].default_value = "out0"
                l = tree.links.new(next(o for o in at.outputs if o.enabled and o.name == "Attribute"), next(i for i in st_.inputs if i.enabled and i.name == "Value"))
                tree.links.new(gi.outputs[0], st_.inputs["Geometry"]); tree.links.new(st_.outputs[0], go.inputs[0])
                bpy.context.view_layer.update()
                if not l.is_valid: bpy.data.node_groups.remove(tree); continue
                mod.node_group = tree; outs = [("out0", b_dt, "Value")]
                cpu, _ = evaluate('CPU', outs); gp, st = evaluate('GPU', outs)
                n, e, i = compare(cpu[0], gp[0], b_dt); pairs += 1
                on_gpu = st["gpu"]["evaluations"] > 0 and not st["unsupported_functions"]
                if n or not on_gpu: print("CONVERSION", "byte color" if byte else a_dt, b_dt, "gpu", on_gpu, "different", n, e, cpu[0][i][:4], gp[0][i][:4], st["unsupported_functions"])
                results.setdefault("NodeImplicitConversion", {"variants": 0, "gpu": 0, "unsupported": {}, "different": [], "max_error": 0.0})
                rr = results["NodeImplicitConversion"]
                if "conversions" not in rr: rr.update(variants=0, gpu=0, conversions=True)
                rr["variants"] += 1; rr["gpu"] += on_gpu
                if n: rr["different"].append([a_dt, b_dt])
                mod.node_group = None; bpy.data.node_groups.remove(tree)
    print("conversions", pairs)
for item in wrong:
    print("WRONG", *item)
print(f"TOTAL variants {total}, not on GPU {cpu_only}, outputs with rounding differences {bad}, wrong {len(wrong)}, {time.time()-t0:.1f}s", flush=True)
if json_path:
    json.dump(results, open(json_path, "w"), indent=1)
if wrong:
    sys.exit(1)
