"""In các tính năng được bật khi biên dịch, và những gì add-on Cycles thấy."""
import bpy

options = bpy.app.build_options
print("OPTIONS", sorted((name, bool(getattr(options, name))) for name in dir(options)
                        if not name.startswith("_") and name not in ("count", "index") and not name.startswith("n_")))
for name in ("alembic", "ffmpeg", "ocio", "oiio", "opensubdiv", "openvdb", "sdl", "usd"):
    print("LIBRARY", name, getattr(getattr(bpy.app, name, None), "version_string", None))
import _cycles
print("CYCLES", {name: getattr(_cycles, name) for name in dir(_cycles) if name.startswith("with_")})
print("CYCLES_DEVICE_TYPES", _cycles.get_device_types())
print("ENGINES", sorted(cls.bl_idname for cls in bpy.types.RenderEngine.__subclasses__()))
print("OPERATORS", sum(len(dir(getattr(bpy.ops, module))) for module in dir(bpy.ops)))
