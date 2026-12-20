"""Blender MCP Lite. Enable to listen, disable to stop."""
import base64
import json
import math
import os
from pathlib import Path
import secrets
import socket
import tempfile
import time

import bpy
from mathutils import Vector

bl_info = {
    "name": "Blender MCP Lite",
    "blender": (4, 2, 0),
    "version": (0, 2, 0),
    "category": "Interface",
}

FILE = Path(os.getenv("BLENDER_MCP_FILE", Path.home() / ".blender-mcp-lite"))
SHAPES = {"cube", "sphere", "plane", "cylinder", "cone", "torus"}
listener = client = None
info = key = ""
buffer = b""
pending = b""
deadline = 0


def inspect_scene(args):
    objects = bpy.context.scene.objects
    if set(args) - {"name", "offset"}:
        raise ValueError("Expected name or offset")
    if "name" in args:
        obj = objects[args["name"]] if isinstance(args["name"], str) else None
        if not obj:
            raise ValueError("Invalid object name")
        mat = obj.active_material
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        axes = list(zip(*(evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box)))
        bounds = [[round(fn(axis), 6) for axis in axes] for fn in (min, max)]
        return dict(name=obj.name, type=obj.type, location=list(obj.location),
                    world_bounds=bounds if obj.type in GEOMETRY else None,
                    rotation=list(map(math.degrees, obj.rotation_euler)), scale=list(obj.scale),
                    rgb=list(mat.diffuse_color[:3]) if mat else None)
    offset = args.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("Expected nonnegative offset")
    return {"total": len(objects), "objects": [[o.name, o.type] for o in objects[offset:offset+24]]}


def edit(item):
    if not isinstance(item, dict) or set(item) - {"name", "shape", "location", "rotation", "scale", "rgb"}:
        raise ValueError("Unexpected edit fields")
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.encode()) > 63 or "\0" in name:
        raise ValueError("Expected name of 1..63 bytes")
    for field in item.keys() - {"name", "shape"}:
        v = item[field]
        if not isinstance(v, list) or len(v) != 3 or not all(
            type(x) in (int, float) and abs(x) <= 1e6 and
            (field != "rgb" or 0 <= x <= 1) for x in v
        ):
            raise ValueError(f"Invalid {field}")
    if "shape" in item:
        shape = item["shape"]
        if shape not in SHAPES or bpy.data.objects.get(name):
            raise ValueError("Invalid shape or name already taken")
        primitive = "uv_sphere" if shape == "sphere" else shape
        op = getattr(bpy.ops.mesh, f"primitive_{primitive}_add")
        options = {} if shape == "torus" else {"enter_editmode": False}
        if "FINISHED" not in op(location=(0, 0, 0), **options):
            raise ValueError("Creation failed")
        obj = bpy.context.object
        obj.name = name
    else:
        obj = bpy.context.scene.objects.get(name)
        if not obj or not obj.is_editable or len(item) < 2:
            raise ValueError("Expected editable object and changes")
    if "rgb" in item:
        if obj.type != "MESH" or obj.data.users > 1:
            raise ValueError("RGB needs a single-user mesh")
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*item["rgb"], 1)
        if obj.material_slots:
            obj.active_material = mat
        else:
            obj.data.materials.append(mat)
    for field in ("location", "scale"):
        if field in item:
            setattr(obj, field, item[field])
    if "rotation" in item:
        obj.rotation_mode = "XYZ"
        obj.rotation_euler = list(map(math.radians, item["rotation"]))
    return obj.name


GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
VIEWS = {"iso": (1, -1.5, 1), "front": (0, -1, 0), "right": (1, 0, 0), "top": (0, 0, 1)}


def preview(args):
    size = args.get("size", 512)
    view = args.get("view", "iso")
    if (set(args) - {"size", "view", "name"} or type(size) is not int
            or size not in (256, 512, 768) or view not in VIEWS):
        raise ValueError("Expected iso/front/right/top and size 256/512/768")
    if "name" in args and not isinstance(args["name"], str):
        raise ValueError("Expected object name")
    if bpy.app.is_job_running("RENDER"):
        raise ValueError("Blender already rendering")

    source = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    objects = [o for o in bpy.context.view_layer.objects if o.visible_get()
               and o.type in GEOMETRY
               and not o.hide_render and ("name" not in args or o.name == args["name"])]
    if not objects:
        raise ValueError("No matching visible geometry")

    # Fit the evaluated world-space bounds in camera coordinates.
    rotation = (-Vector(VIEWS[view])).to_track_quat("-Z", "Y")
    inverse = rotation.inverted().to_matrix().to_4x4()
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for obj in objects:
        evaluated = obj.evaluated_get(graph)
        transform = inverse @ evaluated.matrix_world
        for corner in evaluated.bound_box:
            for i, value in enumerate(transform @ Vector(corner)):
                lo[i], hi[i] = min(lo[i], value), max(hi[i], value)

    # A separate scene keeps the user's camera, output path and shading intact.
    scene = bpy.data.scenes.new("MCP Preview")
    camera = data = None
    try:
        scene.frame_set(source.frame_current, subframe=source.frame_subframe)
        for obj in objects:
            scene.collection.objects.link(obj)
        data = bpy.data.cameras.new("MCP Preview")
        camera = bpy.data.objects.new("MCP Preview", data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        data.type = "ORTHO"
        data.ortho_scale = 1.12 * max(hi[0]-lo[0], hi[1]-lo[1], 0.001)
        distance = max(data.ortho_scale, 1)
        data.clip_end = hi[2] - lo[2] + 2 * distance
        camera.rotation_euler = rotation.to_euler()
        center = (Vector(lo) + Vector(hi)) / 2
        center.z = hi[2] + distance
        camera.location = rotation @ center
        render = scene.render
        render.engine = "BLENDER_WORKBENCH"
        render.resolution_x = render.resolution_y = size
        render.resolution_percentage = 100
        render.image_settings.file_format = "PNG"
        render.image_settings.color_mode = "RGB"
        scene.view_settings.view_transform = "Standard"
        shading = scene.display.shading
        shading.light = "STUDIO"
        shading.color_type = "MATERIAL"
        shading.show_cavity = True
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "preview.png"
            if "FINISHED" not in bpy.ops.render.render(scene=scene.name):
                raise ValueError("Preview cancelled")
            bpy.data.images["Render Result"].save_render(str(path), scene=scene)
            return base64.b64encode(path.read_bytes()).decode("ascii")
    finally:
        bpy.data.scenes.remove(scene)
        if camera:
            bpy.data.objects.remove(camera, do_unlink=True)
        if data:
            bpy.data.cameras.remove(data)


def dispatch(req):
    if not isinstance(req, dict) or req.get("key") != key:
        raise ValueError("Unauthorized")
    args = req["args"]
    if not isinstance(args, dict):
        raise ValueError("Expected arguments object")
    if req["name"] == "scene":
        return inspect_scene(args)
    if req["name"] == "preview":
        return preview(args)
    if req["name"] != "edit" or set(args) != {"items"}:
        raise ValueError("Expected edit items")
    items = args["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 32:
        raise ValueError("Expected 1..32 edits")
    if bpy.context.mode != "OBJECT":
        raise ValueError("Switch Blender to Object Mode")
    done = []
    for index, item in enumerate(items):
        try:
            done.append(edit(item))
        except Exception as exc:
            raise ValueError(f"Item {index+1} failed after {len(done)} completed: {exc}") from exc
    return done


def tick():
    # Nonblocking I/O. Only Blender's main thread touches bpy.
    global client, buffer, pending, deadline
    try:
        if client is None:
            client, _ = listener.accept()
            client.setblocking(False)
            buffer = b""
            pending = b""
            deadline = time.monotonic() + 3
        if not pending and time.monotonic() < deadline:
            chunk = client.recv(65536)
            buffer += chunk
            if chunk and len(buffer) <= 65536:
                if b"\n" not in buffer:
                    return 0.01
                try:
                    reply = {"result": dispatch(json.loads(buffer))}
                except Exception as exc:
                    reply = {"error": str(exc)[:512]}
                pending = json.dumps(reply).encode() + b"\n"
                deadline = time.monotonic() + 3
        if pending and time.monotonic() < deadline:
            pending = pending[client.send(pending):]
            if pending:
                return 0.01
    except BlockingIOError:
        return 0.01 if client else 0.1
    except OSError:
        pass
    if client:
        client.close()
        client = None
    return 0.01


def register():
    global listener, key, info
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    listener.setblocking(False)
    key = secrets.token_hex(32)
    info = f"{listener.getsockname()[1]} {key}"
    try:
        with open(FILE, "w", encoding="ascii", opener=lambda p, f: os.open(p, f, 0o600)) as output:
            output.write(info)
        bpy.app.timers.register(tick, persistent=True)
    except Exception:
        listener.close()
        raise


def unregister():
    global listener, client
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    for sock in (client, listener):
        if sock:
            sock.close()
    listener = client = None
    if FILE.exists() and FILE.read_text() == info:
        FILE.unlink()


if __name__ == "__main__":
    register()
