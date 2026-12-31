"""An ivy-like tree: a long repeat zone in which many small steps depend on each other."""
import bpy, sys, time, json, math
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
def opt(n, d): return type(d)(argv[argv.index(n) + 1]) if n in argv else d
DEVICE = opt("--device", "AUTO"); STEPS = opt("--steps", 120); POINTS = opt("--points", 1800); REPEAT = opt("--repeat", 5)
SECONDS = opt("--seconds", 0.0); GROUPS = opt("--groups", 1); CHEAP = opt("--cheap", 0)
prefs = bpy.context.preferences.system
if hasattr(prefs, "geometry_nodes_device"):
    prefs.geometry_nodes_device = DEVICE
    import gpu; gpu.init()
bpy.ops.wm.read_factory_settings(use_empty=True)
if hasattr(prefs, "geometry_nodes_device"): bpy.context.preferences.system.geometry_nodes_device = DEVICE
scene = bpy.context.scene
def mesh_object(name, verts, faces):
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); ob = bpy.data.objects.new(name, me); scene.collection.objects.link(ob); return ob
cube = mesh_object("Cube", [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (0, 2)], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
plane = mesh_object("Plane", [(-3, -3, 0), (3, -3, 0), (3, 3, 0), (-3, 3, 0)], [(0, 1, 2, 3)])

t = bpy.data.node_groups.new("Ivy", 'GeometryNodeTree')
t.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
t.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
N, L = t.nodes, t.links
def node(kind, **kw):
    n = N.new(kind)
    for k, v in kw.items(): setattr(n, k, v)
    return n
def math(op, a, b=None):
    n = node("ShaderNodeMath", operation=op)
    for i, v in enumerate((a, b)):
        if v is None: continue
        if isinstance(v, (int, float)): n.inputs[i].default_value = v
        else: L.new(v, n.inputs[i])
    return n.outputs[0]
def vmath(op, a, b=None, scale=None):
    n = node("ShaderNodeVectorMath", operation=op)
    for i, v in enumerate((a, b)):
        if v is None: continue
        if isinstance(v, tuple): n.inputs[i].default_value = v
        else: L.new(v, n.inputs[i])
    if scale is not None:
        if isinstance(scale, (int, float)): n.inputs["Scale"].default_value = scale
        else: L.new(scale, n.inputs["Scale"])
    return n.outputs["Value"] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else n.outputs["Vector"]
gi, go = node("NodeGroupInput"), node("NodeGroupOutput")
infos = []
for ob in (cube, plane):
    i = node("GeometryNodeObjectInfo", transform_space='RELATIVE'); i.inputs["Object"].default_value = ob; infos.append(i.outputs["Geometry"])
join = node("GeometryNodeJoinGeometry")
for s in infos: L.new(s, join.inputs[0])
target = join.outputs[0]
points = node("GeometryNodePoints"); points.inputs["Count"].default_value = POINTS
rnd = node("FunctionNodeRandomValue", data_type='FLOAT_VECTOR'); rnd.inputs[0].default_value = (-2, -2, 0); rnd.inputs[1].default_value = (2, 2, 2)
L.new(rnd.outputs[0], points.inputs["Position"])
rin, rout = node("GeometryNodeRepeatInput"), node("GeometryNodeRepeatOutput")
rin.pair_with_output(rout); rin.inputs["Iterations"].default_value = STEPS
L.new(points.outputs[0], rin.inputs["Geometry"])
geo = rin.outputs["Geometry"]; iteration = rin.outputs["Iteration"]
for g in range(GROUPS):
    pos = node("GeometryNodeInputPosition").outputs[0]
    # direction from noise and the direction of the last step
    if CHEAP:
        # The same number of evaluations with simple math instead of noise
        v = vmath('SCALE', pos, scale=1.7)
        for k in range(CHEAP):
            v = vmath('FRACTION' if k % 3 == 2 else 'MULTIPLY_ADD' if k % 3 == 1 else 'SINE', v, (1.3, 0.7, 1.1))
        color = v
    else:
        noise = node("ShaderNodeTexNoise", noise_dimensions='4D'); L.new(pos, noise.inputs["Vector"]); L.new(iteration, noise.inputs["W"]); noise.inputs["Scale"].default_value = 1.7
        color = noise.outputs["Color"]
    old = node("GeometryNodeInputNamedAttribute", data_type='FLOAT_VECTOR'); old.inputs["Name"].default_value = "direction"
    d = vmath('SUBTRACT', color, (0.5, 0.5, 0.5))
    d = vmath('ADD', vmath('SCALE', d, scale=0.6), vmath('SCALE', old.outputs[0], scale=0.8))
    d = vmath('ADD', d, (0.0, 0.0, -0.05)); d = vmath('NORMALIZE', d)
    # keep a part of it that is parallel to the surface
    sample = node("GeometryNodeSampleNearestSurface", data_type='FLOAT_VECTOR'); L.new(target, sample.inputs["Mesh"])
    L.new(node("GeometryNodeInputNormal").outputs[0], sample.inputs["Value"])
    normal = sample.outputs["Value"]
    d = vmath('SUBTRACT', d, vmath('SCALE', normal, scale=vmath('DOT_PRODUCT', d, normal)))
    store = node("GeometryNodeStoreNamedAttribute", data_type='FLOAT_VECTOR'); store.inputs["Name"].default_value = "direction"
    L.new(geo, store.inputs["Geometry"]); L.new(d, store.inputs["Value"]); geo = store.outputs[0]
    # move
    speed = math('MULTIPLY', math('ADD', math('SINE', math('MULTIPLY', iteration, 0.3)), 1.5), 0.02)
    move = node("GeometryNodeSetPosition"); L.new(geo, move.inputs["Geometry"])
    L.new(vmath('SCALE', node_dir := node("GeometryNodeInputNamedAttribute", data_type='FLOAT_VECTOR').outputs[0], scale=speed), move.inputs["Offset"])
    node_dir.node.inputs["Name"].default_value = "direction"; geo = move.outputs[0]
    # stay on the surface
    prox = node("GeometryNodeProximity", target_element='FACES'); L.new(target, prox.inputs[0])
    near = math('LESS_THAN', prox.outputs["Distance"], 0.3)
    mix = node("ShaderNodeMix", data_type='VECTOR'); L.new(near, mix.inputs["Factor"])
    s = [x for x in mix.inputs if x.enabled]; L.new(pos, s[1]); L.new(prox.outputs["Position"], s[2])
    move = node("GeometryNodeSetPosition"); L.new(geo, move.inputs["Geometry"]); L.new([x for x in mix.outputs if x.enabled][0], move.inputs["Position"]); geo = move.outputs[0]
    # age and radius
    for name in ("age", "radius_factor"):
        a = node("GeometryNodeInputNamedAttribute", data_type='FLOAT'); a.inputs["Name"].default_value = name
        v = math('ADD', math('MULTIPLY', a.outputs[0], 0.98), math('MULTIPLY', near, 0.1))
        st = node("GeometryNodeStoreNamedAttribute", data_type='FLOAT'); st.inputs["Name"].default_value = name
        L.new(geo, st.inputs["Geometry"]); L.new(v, st.inputs["Value"]); geo = st.outputs[0]
L.new(geo, rout.inputs["Geometry"]); L.new(rout.outputs["Geometry"], go.inputs[0])
ob = mesh_object("Ivy", [(0, 0, 0)], []); ob.modifiers.new("Ivy", 'NODES').node_group = t
vl = bpy.context.view_layer
def update(i):
    cube.location.x = 0.01 * (i % 7); s = time.perf_counter(); vl.update(); return (time.perf_counter() - s) * 1000
if __name__ == "__main__":
    ts = [update(i) for i in range(REPEAT)]
    if SECONDS:
        s = time.perf_counter(); i = 0; ts = []
        while time.perf_counter() - s < SECONDS: ts.append(update(i)); i += 1
    sysp = bpy.context.preferences.system
    stat = json.loads(sysp.geometry_nodes_gpu_statistics) if hasattr(sysp, "geometry_nodes_gpu_statistics") else {}
    print("IVY", bpy.app.version_string, DEVICE, "steps", STEPS, "groups", GROUPS, "points", POINTS, "cheap", CHEAP, "ms per update:", " ".join("%.0f" % x for x in ts[:12]), "| best %.1f" % min(ts), {k: stat.get(k) for k in ("gpu", "cpu", "failures")} if stat else "", flush=True)
