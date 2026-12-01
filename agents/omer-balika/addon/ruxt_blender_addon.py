"""RuXt Blender Bridge: lets the RuXt Blender agent drive a LIVE Blender session.

Runs inside Blender. It opens a TCP server on 127.0.0.1 only, protected by a random token, and executes
a small set of commands on Blender's main thread (the only thread where bpy is safe).

Two ways to start it:
  * install as an add-on (Edit > Preferences > Add-ons > Install...), then use the "RuXt" tab in the 3D
    view sidebar (N key) and press "Start bridge", or
  * launch Blender with   blender --python ruxt_blender_addon.py   (the RuXt agent does this for you).

Wire protocol: one JSON object per line.
  request : {"id": 1, "token": "...", "cmd": "scene_info", "args": {...}}
  response: {"id": 1, "ok": true, "result": {...}}   or   {"id": 1, "ok": false, "error": "..."}
The port and token are written to  ~/.ruxt/blender_bridge.json  so the local MCP server can find them.
"""

bl_info = {
    "name": "RuXt Blender Bridge",
    "author": "RuXt",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > RuXt",
    "description": "Local socket bridge so the RuXt Blender agent can control this Blender session",
    "category": "Interface",
}

import atexit
import contextlib
import io
import json
import os
import queue
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

try:
    import bpy
except ImportError:  # imported outside Blender (tests); only the pure helpers are usable
    bpy = None

HOST = "127.0.0.1"
DEFAULT_PORT = 9876
PORT_TRIES = 10
MAX_LINE = 4 * 1024 * 1024
COMMAND_TIMEOUT = 600  # seconds the socket thread waits for the main thread
BRIDGE_FILE = Path(os.environ.get("RUXT_BRIDGE_FILE") or (Path.home() / ".ruxt" / "blender_bridge.json"))

STEP_DIR = BRIDGE_FILE.parent / "blender-ui" / "steps"
MAX_STEPS = 200
_steps = []      # finished build steps, oldest first (plain dicts, read from the socket thread)
_current = {}    # the step that is running right now (empty when idle)
_step_lock = threading.Lock()

_state = {"server": None, "thread": None, "token": None, "port": None, "stop": False}
_jobs = queue.Queue()

# ---------------------------------------------------------------------------------------------
# Script guard: only active while a user script runs (a process-wide guard would also block
# Blender's own work). It stops generated code from starting programs, using the network, loading
# native libraries, or modifying files outside the allowed folders. Guard rail, not a sandbox.
# ---------------------------------------------------------------------------------------------

_guard = threading.local()
_guard_installed = False
_WRITE_FLAGS = sum(getattr(os, n, 0) for n in ("O_WRONLY", "O_RDWR", "O_APPEND", "O_CREAT", "O_TRUNC"))
_PROCESS_EVENTS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn",
                   "os.startfile", "ctypes.dlopen", "ctypes.dlsym"}
_NETWORK_EVENTS = {"socket.connect", "socket.bind", "socket.sendto", "socket.getaddrinfo",
                   "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"}
_MUTATING = {"os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,), "os.chmod": (0,), "os.truncate": (0,),
             "os.rename": (0, 1), "os.symlink": (1,), "os.link": (1,), "shutil.rmtree": (0,),
             "shutil.move": (0, 1), "shutil.copyfile": (1,), "shutil.copytree": (1,)}


def _canon(p):
    return os.path.normcase(os.path.realpath(p))


def _inside(path, allowed):
    if isinstance(path, (bytes, bytearray)):
        path = os.fsdecode(path)
    if not isinstance(path, (str, os.PathLike)):
        return True  # file descriptors etc.
    target = _canon(os.fspath(path))
    for root in allowed:
        try:
            if os.path.commonpath([root, target]) == root:
                return True
        except ValueError:
            continue
    return False


def _audit(event, args):
    allowed = getattr(_guard, "allowed", None)
    if allowed is None:
        return  # no user script running on this thread
    if event in _PROCESS_EVENTS:
        raise PermissionError(f"RuXt guard blocked {event}: scripts may not start other programs")
    if event in _NETWORK_EVENTS:
        raise PermissionError(f"RuXt guard blocked {event}: scripts have no network permission")
    if event == "open":
        path, mode, flags = (tuple(args) + (None, None, None))[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                  (isinstance(flags, int) and flags & _WRITE_FLAGS)
        if writing and not _inside(path, allowed):
            raise PermissionError(f"RuXt guard blocked writing outside the project folder ({path})")
        return
    for i in _MUTATING.get(event, ()):
        if i < len(args) and not _inside(args[i], allowed):
            raise PermissionError(f"RuXt guard blocked {event} outside the project folder ({args[i]})")


def _ensure_guard():
    global _guard_installed
    if not _guard_installed:
        sys.addaudithook(_audit)
        _guard_installed = True


@contextlib.contextmanager
def guarded(allowed_dirs):
    _ensure_guard()
    _guard.allowed = [_canon(d) for d in allowed_dirs]
    try:
        yield
    finally:
        _guard.allowed = None


# ---------------------------------------------------------------------------------------------
# Commands (all run on Blender's main thread)
# ---------------------------------------------------------------------------------------------

def _vec(v):
    return [round(float(x), 5) for x in v]


def _blend_info():
    return {
        "blender_version": ".".join(str(x) for x in bpy.app.version),
        "file": bpy.data.filepath or None,
        "is_dirty": bool(bpy.data.is_dirty),
    }


def cmd_ping(_a):
    return {"pong": True, **_blend_info()}


def cmd_scene_info(a):
    limit = max(1, min(int(a.get("max_objects", 200)), 1000))
    scene = bpy.context.scene
    objs = []
    for ob in list(scene.objects)[:limit]:
        objs.append({
            "name": ob.name, "type": ob.type, "location": _vec(ob.location),
            "rotation_euler": _vec(ob.rotation_euler), "scale": _vec(ob.scale),
            "parent": ob.parent.name if ob.parent else None,
            "collections": [c.name for c in ob.users_collection],
            "visible": ob.visible_get(),
            "materials": [s.material.name for s in ob.material_slots if s.material],
            "modifiers": [m.type for m in ob.modifiers],
        })
    r = scene.render
    return {
        **_blend_info(),
        "scene": scene.name,
        "scenes": [s.name for s in bpy.data.scenes],
        "object_count": len(scene.objects),
        "objects": objs,
        "truncated": len(scene.objects) > limit,
        "active_object": bpy.context.view_layer.objects.active.name if bpy.context.view_layer.objects.active else None,
        "selected": [o.name for o in scene.objects if o.select_get()],
        "collections": [c.name for c in bpy.data.collections],
        "materials": [m.name for m in bpy.data.materials],
        "frame": {"start": scene.frame_start, "end": scene.frame_end, "current": scene.frame_current, "fps": r.fps},
        "render": {"engine": r.engine, "resolution": [r.resolution_x, r.resolution_y],
                   "percentage": r.resolution_percentage, "camera": scene.camera.name if scene.camera else None},
        "unit_system": scene.unit_settings.system,
    }


def cmd_object_info(a):
    ob = bpy.data.objects.get(str(a.get("name", "")))
    if ob is None:
        raise ValueError(f"No object named {a.get('name')!r}")
    info = {
        "name": ob.name, "type": ob.type, "location": _vec(ob.location),
        "rotation_euler": _vec(ob.rotation_euler), "scale": _vec(ob.scale),
        "dimensions": _vec(ob.dimensions), "parent": ob.parent.name if ob.parent else None,
        "modifiers": [{"name": m.name, "type": m.type} for m in ob.modifiers],
        "materials": [s.material.name for s in ob.material_slots if s.material],
        "visible": ob.visible_get(),
    }
    if ob.type == "MESH":
        me = ob.data
        info["mesh"] = {"vertices": len(me.vertices), "edges": len(me.edges), "polygons": len(me.polygons)}
    if ob.type == "LIGHT":
        info["light"] = {"type": ob.data.type, "energy": ob.data.energy, "color": _vec(ob.data.color)}
    if ob.type == "CAMERA":
        info["camera"] = {"lens": ob.data.lens, "type": ob.data.type}
    return info


def _find_view3d():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if region:
                    return win, area, region
    return None


def cmd_screenshot(a):
    """Capture the 3D viewport to a PNG (needs a Blender window); falls back to a small OpenGL render."""
    out = Path(str(a.get("path") or Path(tempfile.gettempdir()) / "ruxt_blender_view.png"))
    out.parent.mkdir(parents=True, exist_ok=True)
    found = _find_view3d()
    if found:
        win, area, region = found
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.screen.screenshot_area(filepath=str(out))
        return {"path": str(out), "method": "viewport"}
    scene, r = bpy.context.scene, bpy.context.scene.render
    old = (r.resolution_x, r.resolution_y, r.resolution_percentage, r.filepath, r.image_settings.file_format)
    try:
        r.resolution_x, r.resolution_y, r.resolution_percentage = 960, 540, 100
        r.image_settings.file_format = "PNG"
        r.filepath = str(out)
        bpy.ops.render.opengl(write_still=True, view_context=False)
    finally:
        r.resolution_x, r.resolution_y, r.resolution_percentage, r.filepath, r.image_settings.file_format = old
    return {"path": str(out), "method": "opengl_render"}


def _exec_script(a):
    code = a.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    allowed = [d for d in (a.get("allowed_dirs") or []) if isinstance(d, str)]
    import math, random
    ns = {"__name__": "__ruxt_script__", "bpy": bpy, "math": math, "random": random}
    try:
        import bmesh, mathutils
        ns.update(bmesh=bmesh, mathutils=mathutils, Vector=mathutils.Vector, Euler=mathutils.Euler)
    except ImportError:
        pass
    buf = io.StringIO()
    try:
        compiled = compile(code, "<ruxt_script>", "exec")
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf), guarded(allowed):
            exec(compiled, ns)
    except BaseException as exc:  # SystemExit/KeyboardInterrupt from a script must not kill Blender
        tb = traceback.format_exc(limit=6)
        return {"executed": False, "error": f"{type(exc).__name__}: {exc}", "traceback": tb[-3000:], "output": buf.getvalue()[-6000:]}
    return {"executed": True, "output": buf.getvalue()[-6000:], **_blend_info()}


# ---- "watch it being built": per-step status bar text, highlight of what was added, framing, snapshot ----

def _set_status(text):
    try:
        bpy.context.workspace.status_text_set(text)
    except Exception:
        pass


def _redraw_viewports():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                area.tag_redraw()
    except Exception:
        pass


def _highlight_and_frame(created, frame_scene):
    """Select what the step just added (orange outline) and keep the whole model in view."""
    try:
        objs = [bpy.data.objects[n] for n in created if n in bpy.data.objects]
        view_layer = bpy.context.view_layer
        if frame_scene:
            found = _find_view3d()
            body = [o for o in _framing_objects()]
            if found and body:
                for o in bpy.context.scene.objects:
                    o.select_set(o in body)
                prefs = bpy.context.preferences.view
                old_smooth = prefs.smooth_view
                prefs.smooth_view = 0  # jump, so the snapshot taken right after already shows the final framing
                win, area, region = found
                try:
                    with bpy.context.temp_override(window=win, area=area, region=region):
                        bpy.ops.view3d.view_selected(use_all_regions=False)
                finally:
                    prefs.smooth_view = old_smooth
        for o in bpy.context.scene.objects:
            o.select_set(False)
        for o in objs:
            if o.visible_get():
                o.select_set(True)
        if objs:
            view_layer.objects.active = objs[0]
    except Exception:
        pass  # a presentation nicety must never fail the user's script


def cmd_execute_code(a):
    """Run a script. With `step` (a short title) the run is shown as one build step the user can watch."""
    step = str(a.get("step") or "").strip()[:80]
    if a.get("new_build"):
        with _step_lock:
            _steps.clear()
        if STEP_DIR.is_dir():
            for f in STEP_DIR.glob("step-*.png"):
                with contextlib.suppress(OSError):
                    f.unlink()
    with _step_lock:
        n = (_steps[-1]["n"] + 1) if _steps else 1
    before = {o.name for o in bpy.data.objects}
    t0 = time.time()
    if step:
        _current.clear()
        _current.update(n=n, title=step, started=t0)
        _set_status(f"RuXt  |  Step {n}: {step} ...")
        _redraw_viewports()
    result = _exec_script(a)
    if not step:
        return result
    created = sorted(o.name for o in bpy.data.objects if o.name not in before)
    ok = bool(result.get("executed"))
    image = None
    if ok:
        _highlight_and_frame(created, a.get("frame", True))
        _redraw_viewports()
        if a.get("snapshot", True):
            try:
                STEP_DIR.mkdir(parents=True, exist_ok=True)
                image = f"step-{n:03d}.png"
                cmd_screenshot({"path": str(STEP_DIR / image)})
            except Exception:
                image = None
    record = {"n": n, "title": step, "ok": ok, "created": created[:40], "created_count": len(created),
              "ms": int((time.time() - t0) * 1000), "image": image, "at": time.time()}
    if not ok:
        record["error"] = result.get("error")
    with _step_lock:
        _steps.append(record)
        del _steps[:-MAX_STEPS]
    _current.clear()
    _set_status(f"RuXt  |  Step {n} done: {step}" if ok else f"RuXt  |  Step {n} failed: {step}")
    return {**result, "step": n, "created": created[:40], "snapshot": image}


def steps_snapshot():
    """Plain data for the UI; safe to call from the socket thread while a script runs on the main thread."""
    with _step_lock:
        done = list(_steps)
    cur = dict(_current)
    return {"steps": done, "current": ({"n": cur["n"], "title": cur["title"],
                                         "running_ms": int((time.time() - cur["started"]) * 1000)} if cur else None)}


def cmd_render(a):
    """Render the active camera. Per-call engine / resolution / samples overrides are put back afterwards,
    so a final render never leaves the user's scene settings changed."""
    scene = bpy.context.scene
    r = scene.render
    out = Path(str(a.get("path") or Path(tempfile.gettempdir()) / "ruxt_render.png"))
    out.parent.mkdir(parents=True, exist_ok=True)
    animation = bool(a.get("animation", False))
    if scene.camera is None:
        raise ValueError("The scene has no active camera; create one and set scene.camera first.")
    cycles = getattr(scene, "cycles", None)
    saved = (r.engine, r.resolution_x, r.resolution_y, r.filepath, r.image_settings.file_format,
             cycles.samples if cycles is not None else None)
    try:
        if a.get("engine") in ("CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"):
            r.engine = a["engine"]
        if a.get("resolution_x"):
            r.resolution_x = int(a["resolution_x"])
        if a.get("resolution_y"):
            r.resolution_y = int(a["resolution_y"])
        if a.get("samples") and r.engine == "CYCLES" and cycles is not None:
            cycles.samples = int(a["samples"])
        r.filepath = str(out)
        if animation:
            bpy.ops.render.render(animation=True)
            return {"path": str(out), "animation": True, "frames": [scene.frame_start, scene.frame_end]}
        r.image_settings.file_format = "PNG"
        bpy.ops.render.render(write_still=True)
        return {"path": str(out), "animation": False, "resolution": [r.resolution_x, r.resolution_y]}
    finally:
        r.engine, r.resolution_x, r.resolution_y, r.filepath, r.image_settings.file_format = saved[:5]
        if cycles is not None and saved[5] is not None:
            cycles.samples = saved[5]


def cmd_save(a):
    path = a.get("path")
    if path:
        bpy.ops.wm.save_as_mainfile(filepath=str(path))
    elif bpy.data.filepath:
        bpy.ops.wm.save_mainfile()
    else:
        raise ValueError("This project has never been saved; pass a path.")
    return {"saved": bpy.data.filepath}


def cmd_open(a):
    path = Path(str(a.get("path", "")))
    if path.suffix.lower() != ".blend" or not path.is_file():
        raise ValueError("path must be an existing .blend file")
    bpy.ops.wm.open_mainfile(filepath=str(path))
    return {"opened": str(path)}


def cmd_export(a):
    path = Path(str(a.get("path", "")))
    ext = path.suffix.lower()
    selected = bool(a.get("selected_only", False))
    path.parent.mkdir(parents=True, exist_ok=True)
    if ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(filepath=str(path), use_selection=selected)
    elif ext == ".fbx":
        bpy.ops.export_scene.fbx(filepath=str(path), use_selection=selected)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_export"):
            bpy.ops.wm.obj_export(filepath=str(path), export_selected_objects=selected)
        else:
            bpy.ops.export_scene.obj(filepath=str(path), use_selection=selected)
    else:
        raise ValueError("Supported export types: .glb .gltf .fbx .obj")
    return {"exported": str(path)}


def cmd_import(a):
    path = Path(str(a.get("path", "")))
    ext = path.suffix.lower()
    if not path.is_file():
        raise ValueError("path must be an existing file")
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    else:
        raise ValueError("Supported import types: .glb .gltf .fbx .obj")
    return {"imported": str(path)}



# ---- looking at the work: named camera angles, material shading, and numeric checks ----------------------------

AXIS_VIEWS = {"front": "FRONT", "back": "BACK", "left": "LEFT", "right": "RIGHT", "top": "TOP", "bottom": "BOTTOM"}
SHADINGS = ("WIREFRAME", "SOLID", "MATERIAL", "RENDERED")
BODY_TYPES = {"MESH", "CURVE", "SURFACE", "META", "FONT"}


def _body_objects():
    return [o for o in bpy.context.scene.objects if o.type in BODY_TYPES and o.visible_get()]


def _framing_objects():
    """Objects that define 'the model' for framing: everything visible except endless backdrops such as the sea."""
    objs = [o for o in _body_objects() if not o.get("ruxt_infinite")]
    return objs or _body_objects()


def _set_space_shading(space, kind):
    """Set viewport shading; some modes do not exist for every render engine (no Material Preview with Workbench)."""
    try:
        space.shading.type = kind
        return True
    except TypeError:
        return False


def _set_shading_everywhere(kind):
    """Material preview shows the colours the agent assigns; solid mode does not."""
    if kind not in SHADINGS:
        return
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                _set_space_shading(area.spaces.active, kind)


def cmd_shading(a):
    kind = str(a.get("shading", "")).upper()
    if kind not in SHADINGS:
        raise ValueError(f"shading must be one of {', '.join(SHADINGS)}")
    _set_shading_everywhere(kind)
    return {"shading": kind}


def _frame_bodies(win, area, region):
    """Frame every visible model object in this viewport, then give the user's selection back."""
    body = _framing_objects()
    if not body:
        return
    sel = [o.name for o in bpy.context.scene.objects if o.select_get()]
    active = bpy.context.view_layer.objects.active
    prefs = bpy.context.preferences.view
    old_smooth = prefs.smooth_view
    try:
        for o in bpy.context.scene.objects:
            o.select_set(o in body)
        prefs.smooth_view = 0
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.view3d.view_selected(use_all_regions=False)
    finally:
        prefs.smooth_view = old_smooth
        for o in bpy.context.scene.objects:
            o.select_set(o.name in sel)
        if active and active.name in bpy.data.objects:
            bpy.context.view_layer.objects.active = active


def _scale_png(path, max_width):
    img = bpy.data.images.load(str(path))
    try:
        w, h = img.size
        if max_width and w > max_width:
            img.scale(int(max_width), max(1, int(h * max_width / w)))
            img.filepath_raw = str(path)
            img.file_format = "PNG"
            img.save()
    finally:
        bpy.data.images.remove(img)


def _set_view(v, win, area, region):
    """Point the 3D viewport at a named angle. Returns None, or a short problem description."""
    import math
    from mathutils import Euler
    r3d = area.spaces.active.region_3d
    if v == "current":
        return None
    if v in AXIS_VIEWS:
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.view3d.view_axis(type=AXIS_VIEWS[v])
        _frame_bodies(win, area, region)
        return None
    if v in ("iso", "iso_back"):
        r3d.view_perspective = "PERSP"
        r3d.view_rotation = Euler((math.radians(63), 0, math.radians(38 if v == "iso" else 218))).to_quaternion()
        _frame_bodies(win, area, region)
        return None
    if v == "camera":
        if bpy.context.scene.camera is None:
            return "the scene has no active camera"
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.view3d.view_camera()
        return None
    return "unknown view"


def cmd_capture(a):
    """Capture the 3D viewport from one or more named angles without disturbing the user's own view.
    views: front back left right top bottom iso iso_back camera current."""
    views = [str(v) for v in (a.get("views") or ["current"])][:6]
    out_dir = Path(str(a.get("dir") or Path(tempfile.gettempdir()) / "ruxt_views"))
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "".join(c for c in str(a.get("prefix") or "view") if c.isalnum() or c in "-_")[:40] or "view"
    max_width = max(160, min(int(a.get("max_width") or 800), 2000))
    shading = str(a.get("shading") or "").upper() or None
    if shading and shading not in SHADINGS:
        raise ValueError(f"shading must be one of {', '.join(SHADINGS)}")
    found = _find_view3d()
    if not found:
        raise ValueError("No 3D viewport is open in Blender, so there is nothing to capture.")
    win, area, region = found
    space = area.spaces.active
    r3d = space.region_3d
    saved = (r3d.view_rotation.copy(), r3d.view_location.copy(), r3d.view_distance, r3d.view_perspective, space.shading.type)
    prefs = bpy.context.preferences.view
    old_smooth = prefs.smooth_view
    shots = []
    try:
        prefs.smooth_view = 0
        if shading:
            _set_space_shading(space, shading)
        for v in views:
            problem = _set_view(v, win, area, region)
            if problem:
                shots.append({"view": v, "error": problem})
                continue
            _redraw_viewports()
            path = out_dir / f"{prefix}-{v}.png"
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.screen.screenshot_area(filepath=str(path))
            _scale_png(path, max_width)
            shots.append({"view": v, "path": str(path)})
    finally:
        prefs.smooth_view = old_smooth
        r3d.view_rotation, r3d.view_location, r3d.view_distance, r3d.view_perspective = saved[0], saved[1], saved[2], saved[3]
        space.shading.type = saved[4] if not a.get("keep_shading") else space.shading.type
        _redraw_viewports()
    return {"shots": shots, "shading": space.shading.type}


def _hex(color):
    r, g, b = (max(0, min(255, int(round(c ** (1 / 2.2) * 255)))) for c in color[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def _base_color(ob):
    for slot in ob.material_slots:
        mat = slot.material
        if not mat:
            continue
        if mat.use_nodes and mat.node_tree:
            node = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if node is not None:
                return {"material": mat.name, "base_color": _hex(node.inputs["Base Color"].default_value)}
        return {"material": mat.name, "base_color": _hex(mat.diffuse_color)}
    return None


def cmd_inspect(a):
    """Numbers instead of eyes: sizes and positions of every part, loose/floating parts, left-right asymmetry,
    parts outside the camera frame, colours. Lets a model without vision still check proportions and contact."""
    from mathutils import Vector
    tol_frac = 0.01
    body = _body_objects()[:150]
    parts = []
    for o in body:
        corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
        mn = [min(c[i] for c in corners) for i in range(3)]
        mx = [max(c[i] for c in corners) for i in range(3)]
        parts.append({"name": o.name, "type": o.type, "min": _vec(mn), "max": _vec(mx),
                      "size": _vec([mx[i] - mn[i] for i in range(3)]), "center": _vec([(mx[i] + mn[i]) / 2 for i in range(3)]),
                      "parent": o.parent.name if o.parent else None, "modifiers": [m.type for m in o.modifiers],
                      "color": _base_color(o)})
    result = {"part_count": len(parts), "shading": None, "parts": parts}
    found = _find_view3d()
    if found:
        result["shading"] = found[1].spaces.active.shading.type
    if not parts:
        return result
    omin = [min(p["min"][i] for p in parts) for i in range(3)]
    omax = [max(p["max"][i] for p in parts) for i in range(3)]
    size = [omax[i] - omin[i] for i in range(3)]
    diag = max(1e-6, (size[0] ** 2 + size[1] ** 2 + size[2] ** 2) ** 0.5)
    tol = diag * tol_frac
    result["overall"] = {"min": _vec(omin), "max": _vec(omax), "size": _vec(size), "height_z": round(size[2], 4),
                         "lowest_z": round(omin[2], 4)}

    def gap(p, q):
        d = [max(p["min"][i] - q["max"][i], q["min"][i] - p["max"][i], 0.0) for i in range(3)]
        return (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5

    floating = []
    if len(parts) > 1:
        for p in parts:
            nearest = min(gap(p, q) for q in parts if q is not p)
            if nearest > tol:
                floating.append({"name": p["name"], "gap_to_nearest_part": round(nearest, 4)})
    result["floating_parts"] = floating

    asym = []
    names = {p["name"]: p for p in parts}
    cx0 = (omin[0] + omax[0]) / 2
    for name, p in names.items():
        for left, right in (("_L", "_R"), (".L", ".R"), ("_l", "_r"), (".l", ".r"), ("Left", "Right"), ("left", "right")):
            if left in name:
                other = names.get(name.replace(left, right, 1))
                if other:
                    dsz = max(abs(p["size"][i] - other["size"][i]) for i in range(3))
                    dpos = abs((p["center"][0] - cx0) + (other["center"][0] - cx0))
                    if dsz > 0.1 * max(p["size"]) or dpos > 0.05 * diag:
                        asym.append({"pair": [name, other["name"]], "size_difference": round(dsz, 4), "mirror_offset": round(dpos, 4)})
    result["asymmetric_pairs"] = asym

    cam = bpy.context.scene.camera
    if cam is not None:
        from bpy_extras.object_utils import world_to_camera_view
        scene = bpy.context.scene
        outside = []
        for o in body:
            pts = [world_to_camera_view(scene, cam, o.matrix_world @ Vector(c)) for c in o.bound_box]
            if all(not (0 <= v.x <= 1 and 0 <= v.y <= 1) for v in pts):
                outside.append(o.name)
        result["outside_camera"] = outside
    else:
        result["outside_camera"] = None
    result["lights"] = [o.name for o in bpy.context.scene.objects if o.type == "LIGHT"]
    result["camera"] = cam.name if cam else None
    return result



# ---- animation: frames, playback, preview video, filmstrip, rigging and motion presets --------------------------------

def _fcurves(ob):
    """All fcurves of an object's action on Blender 4.x (action.fcurves) and 5.x (layers/strips/channelbag)."""
    ad = ob.animation_data
    act = ad.action if ad else None
    if not act:
        return []
    if hasattr(act, "fcurves"):
        return list(act.fcurves)
    out = []
    slot = getattr(ad, "action_slot", None)
    for layer in act.layers:
        for strip in layer.strips:
            cb = strip.channelbag(slot) if slot is not None else None
            if cb is not None:
                out.extend(cb.fcurves)
    return out


def cmd_set_frame(a):
    scene = bpy.context.scene
    frame = int(a.get("frame"))
    scene.frame_set(frame)
    _redraw_viewports()
    return {"frame": scene.frame_current}


def cmd_animation_info(_a):
    scene = bpy.context.scene
    animated = []
    for ob in bpy.data.objects:
        fcs = _fcurves(ob)
        if not fcs:
            continue
        frames = [kp.co[0] for fc in fcs for kp in fc.keyframe_points]
        animated.append({"name": ob.name, "type": ob.type, "action": ob.animation_data.action.name, "curves": len(fcs),
                         "keys": len(frames), "first": min(frames) if frames else None, "last": max(frames) if frames else None,
                         "looping": any(m.type == "CYCLES" for fc in fcs for m in fc.modifiers)})
    return {"fps": scene.render.fps, "frame_start": scene.frame_start, "frame_end": scene.frame_end, "frame": scene.frame_current,
            "playing": bool(bpy.context.screen.is_animation_playing) if bpy.context.screen else False,
            "animated": animated[:60], "armatures": [o.name for o in bpy.data.objects if o.type == "ARMATURE"]}


def cmd_play(a):
    found = _find_view3d()
    if not found:
        raise ValueError("No 3D viewport is open in Blender.")
    win, area, region = found
    want = str(a.get("action") or "toggle")
    playing = bool(win.screen.is_animation_playing)
    if want in ("start", "toggle") and not playing or want in ("stop", "toggle") and playing:
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.screen.animation_play()
    return {"playing": bool(win.screen.is_animation_playing), "frame": bpy.context.scene.frame_current}


def cmd_filmstrip(a):
    """Stills of the same view at several frames (to judge motion), then put the timeline back."""
    scene = bpy.context.scene
    frames = [int(f) for f in (a.get("frames") or [])][:8]
    if not frames:
        raise ValueError("frames must list 1-8 frame numbers")
    keep = scene.frame_current
    shots = []
    try:
        for f in frames:
            scene.frame_set(f)
            res = cmd_capture({**a, "views": [a.get("view") or "iso"], "prefix": f"{a.get('prefix') or 'film'}-f{f:04d}"})
            for shot in res["shots"]:
                shots.append({**shot, "frame": f})
    finally:
        scene.frame_set(keep)
        _redraw_viewports()
    return {"shots": shots}


def cmd_playblast(a):
    """Render the animation from the viewport (fast) to an MP4 the user can play in the RuXt panel."""
    scene = bpy.context.scene
    r = scene.render
    out = Path(str(a.get("path")))
    out.parent.mkdir(parents=True, exist_ok=True)
    found = _find_view3d()
    if not found:
        raise ValueError("No 3D viewport is open in Blender, so a viewport preview cannot be rendered.")
    win, area, region = found
    space = area.spaces.active
    r3d = space.region_3d
    start = int(a.get("start") or scene.frame_start)
    end = int(a.get("end") or scene.frame_end)
    if end < start:
        raise ValueError("end must not be before start")
    if end - start + 1 > 600:
        raise ValueError("a preview is limited to 600 frames")
    width = max(160, min(int(a.get("width") or 960), 1920))
    height = max(90, int(width * r.resolution_y / max(1, r.resolution_x)) // 2 * 2)
    view = str(a.get("view") or "iso")
    ff = r.ffmpeg
    saved_scene = (scene.frame_start, scene.frame_end, scene.frame_current, r.filepath, r.resolution_x, r.resolution_y,
                   r.resolution_percentage, r.image_settings.file_format, ff.format, ff.codec, ff.constant_rate_factor,
                   ff.ffmpeg_preset)
    saved_view = (r3d.view_rotation.copy(), r3d.view_location.copy(), r3d.view_distance, r3d.view_perspective, space.shading.type)
    media = getattr(r.image_settings, "media_type", None)  # Blender 5.x: video is a media type, not an image format
    prefs = bpy.context.preferences.view
    old_smooth = prefs.smooth_view
    stem = out.with_suffix("")
    for old in out.parent.glob(stem.name + "*.mp4"):
        with contextlib.suppress(OSError):
            old.unlink()
    try:
        prefs.smooth_view = 0
        _set_space_shading(space, "MATERIAL")
        problem = _set_view(view, win, area, region)
        if problem:
            raise ValueError(f"view: {problem}")
        scene.frame_start, scene.frame_end = start, end
        r.resolution_x, r.resolution_y, r.resolution_percentage = width, height, 100
        if media is not None:
            r.image_settings.media_type = "VIDEO"
        r.image_settings.file_format = "FFMPEG"
        ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset = "MPEG4", "H264", "MEDIUM", "REALTIME"
        r.filepath = str(stem)
        with bpy.context.temp_override(window=win, area=area, region=region):
            bpy.ops.render.opengl(animation=True, view_context=True)
    finally:
        prefs.smooth_view = old_smooth
        r3d.view_rotation, r3d.view_location, r3d.view_distance, r3d.view_perspective = saved_view[:4]
        space.shading.type = saved_view[4]
        if media is not None:
            r.image_settings.media_type = media
        (scene.frame_start, scene.frame_end, cur, r.filepath, r.resolution_x, r.resolution_y, r.resolution_percentage,
         r.image_settings.file_format, ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset) = saved_scene
        scene.frame_set(cur)
        _redraw_viewports()
    produced = sorted(out.parent.glob(stem.name + "*.mp4"), key=lambda f: f.stat().st_mtime)
    if not produced:
        raise ValueError("Blender finished but wrote no video (is FFmpeg available in this Blender build?)")
    if produced[-1] != out:
        with contextlib.suppress(OSError):
            out.unlink()
        produced[-1].replace(out)
    return {"path": str(out), "frames": end - start + 1, "fps": r.fps, "size": [width, height], "bytes": out.stat().st_size}


# ---- rigging a human mesh with Rigify -------------------------------------------------------------------------

def _eval_points(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    e = ob.evaluated_get(dg)
    me = e.to_mesh()
    pts = [e.matrix_world @ v.co for v in me.vertices]
    e.to_mesh_clear()
    return pts


def cmd_rig_human(a):
    """Fit Rigify's human metarig to a mesh, generate the control rig and bind the mesh with automatic weights."""
    from mathutils import Vector
    body = bpy.data.objects.get(str(a.get("body", "")))
    if body is None or body.type != "MESH":
        raise ValueError(f"body must be the name of a mesh object, got {a.get('body')!r}")
    blocking = [m.type for m in body.modifiers if m.type not in ("ARMATURE",)]
    if blocking:
        raise ValueError(f"Apply the modifiers on {body.name} first ({', '.join(blocking)}); a rig needs real geometry.")
    if body.parent is not None and body.parent.type == "ARMATURE":
        raise ValueError(f"{body.name} is already bound to the rig {body.parent.name}.")
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.preferences.addon_enable(module="rigify")
    corners = [body.matrix_world @ Vector(c) for c in body.bound_box]
    height = max(c.z for c in corners) - min(c.z for c in corners)
    if height < 0.2:
        raise ValueError("The body is too small to rig (height under 0.2 m). Is it scaled correctly?")
    cx = sum(c.x for c in corners) / 8.0
    cy = sum(c.y for c in corners) / 8.0
    floor = min(c.z for c in corners)
    for ob in bpy.context.scene.objects:
        ob.select_set(False)
    bpy.ops.object.armature_human_metarig_add()
    meta = bpy.context.active_object
    meta.name = "metarig"
    meta.scale = (height / meta.dimensions.z,) * 3
    meta.location = (cx, cy, floor)
    bpy.context.view_layer.update()
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    old = bpy.data.objects.get("rig")
    if old is not None and old.type == "ARMATURE":
        bpy.data.objects.remove(old, do_unlink=True)
    bpy.ops.pose.rigify_generate()
    rig = bpy.data.objects.get("rig")
    if rig is None:
        raise ValueError("Rigify did not create a rig object.")
    for ob in bpy.context.scene.objects:
        ob.select_set(False)
    body.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    meta.hide_set(True)
    me = body.data
    unweighted = sum(1 for v in me.vertices if not v.groups)
    moved = None
    probe = rig.pose.bones.get("hand_ik.L")
    if probe is not None:
        before = _eval_points(body)
        keep = probe.location.copy()
        probe.location = (0, 0, 0.3 * height / 1.75)
        bpy.context.view_layer.update()
        after = _eval_points(body)
        moved = sum(1 for p, q in zip(before, after) if (p - q).length > 0.02)
        probe.location = keep
        bpy.context.view_layer.update()
    controls = [b.name for b in rig.pose.bones if b.name.split(".")[0] in
                ("root", "torso", "hips", "chest", "head", "neck", "hand_ik", "foot_ik", "upper_arm_fk", "forearm_fk", "thigh_fk", "shin_fk")]
    warnings = []
    if moved is not None and moved < max(20, len(me.vertices) // 100):
        warnings.append("Moving the left hand control barely deformed the mesh: the arms are probably not in a T/A pose, or the body "
                        "is not one connected mesh. Check live_views and fix the pose or the weights.")
    if unweighted:
        warnings.append(f"{unweighted} vertices have no weight and will not follow the rig.")
    return {"rig": rig.name, "metarig": meta.name, "body": body.name, "bones": len(rig.data.bones), "vertex_groups": len(body.vertex_groups),
            "unweighted_vertices": unweighted, "deform_test_vertices_moved": moved, "controls": sorted(controls), "warnings": warnings}



RIG_LANDMARKS = ["spine", "spine.001", "spine.002", "spine.003", "spine.004", "spine.005", "spine.006", "shoulder.L", "upper_arm.L",
                 "forearm.L", "hand.L", "thumb.01.L", "f_middle.01.L", "pelvis.L", "thigh.L", "shin.L", "foot.L", "toe.L", "heel.02.L"]


def cmd_metarig_joints(a):
    """Joint positions of Rigify's human metarig for a person of the given height (feet at z=0, facing -Y, centred on x=0).
    A body built through these points lines up with the rig, so automatic weights work."""
    height = max(0.3, min(float(a.get("height") or 1.75), 10.0))
    before = {o.name for o in bpy.data.objects}
    bpy.ops.preferences.addon_enable(module="rigify")
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in bpy.context.scene.objects:
        ob.select_set(False)
    bpy.ops.object.armature_human_metarig_add()
    meta = bpy.context.active_object
    try:
        factor = height / meta.dimensions.z
        floor = min((meta.matrix_world @ b.head_local).z for b in meta.data.bones)
        joints = {}
        for name in RIG_LANDMARKS:
            bone = meta.data.bones.get(name)
            if bone is None:
                continue
            h = meta.matrix_world @ bone.head_local
            t = meta.matrix_world @ bone.tail_local
            joints[name] = {"head": [round(h.x * factor, 4), round(h.y * factor, 4), round((h.z - floor) * factor, 4)],
                            "tail": [round(t.x * factor, 4), round(t.y * factor, 4), round((t.z - floor) * factor, 4)]}
    finally:
        data = meta.data
        bpy.data.objects.remove(meta, do_unlink=True)
        if data.users == 0:
            bpy.data.armatures.remove(data)
    return {"height": height, "note": "Mirror the .L joints across x=0 for the right side. Pass these as vertices of the Skin-modifier skeleton.",
            "joints": joints, "created_nothing": not (set(o.name for o in bpy.data.objects) - before)}


# ---- motion presets (walk, idle, wave) on a Rigify rig ------------------------------------------------------------

def _world_head(rig, name):
    dg = bpy.context.evaluated_depsgraph_get()
    pb = rig.evaluated_get(dg).pose.bones[name]
    return rig.matrix_world @ pb.head


def _local_for_world_delta(rig, name):
    """Matrix that turns a WORLD displacement into the bone's `location` value (measured, so any bone orientation works)."""
    from mathutils import Matrix
    pb = rig.pose.bones[name]
    base = pb.location.copy()
    bpy.context.view_layer.update()
    h0 = _world_head(rig, name)
    cols = []
    step = 0.1
    for i in range(3):
        loc = base.copy()
        loc[i] += step
        pb.location = loc
        bpy.context.view_layer.update()
        cols.append((_world_head(rig, name) - h0) / step)
    pb.location = base
    bpy.context.view_layer.update()
    m = Matrix((cols[0], cols[1], cols[2])).transposed()
    return m.inverted_safe()


PRESETS = {"walk": 24, "idle": 96, "wave": 48}


def cmd_animate(a):
    import math
    from mathutils import Vector
    preset = str(a.get("preset", ""))
    if preset not in PRESETS:
        raise ValueError(f"preset must be one of {', '.join(PRESETS)}")
    rig = bpy.data.objects.get(str(a.get("rig") or "rig"))
    if rig is None or rig.type != "ARMATURE" or "hand_ik.L" not in rig.pose.bones:
        raise ValueError("No Rigify rig found. Run live_rig_human first (or pass rig=<name of the generated rig>).")
    scene = bpy.context.scene
    n = int(a.get("frames") or PRESETS[preset])
    n = max(8, min(n, 240))
    strength = max(0.2, min(float(a.get("strength") or 1.0), 3.0))
    forward = Vector((0, -1, 0))  # characters face -Y (front view looks along +Y)
    forward_label = str(a.get("forward") or "-Y")
    if forward_label == "+Y":
        forward = Vector((0, 1, 0))
    up = Vector((0, 0, 1))
    side = forward.cross(up)  # the character's RIGHT (forward x up, right-handed, Z up)
    height = max(c.z for c in [rig.matrix_world @ Vector(c) for c in rig.bound_box]) - min(c.z for c in [rig.matrix_world @ Vector(c) for c in rig.bound_box])
    k = max(0.3, height / 1.75) * strength

    bpy.context.view_layer.objects.active = rig
    if rig.animation_data:
        rig.animation_data_clear()
    names = ["torso", "foot_ik.L", "foot_ik.R", "hand_ik.L", "hand_ik.R"]
    for nm in names:
        if nm not in rig.pose.bones:
            raise ValueError(f"The rig has no control called {nm!r}; was it generated by Rigify's human metarig?")
        rig.pose.bones[nm].location = (0, 0, 0)
    bpy.context.view_layer.update()
    mats = {nm: _local_for_world_delta(rig, nm) for nm in names}

    def frames_for(preset):
        if preset in ("walk", "idle"):
            return list(range(1, n + 2)), True
        return [1, 1 + n // 6, 1 + n // 3, 1 + n // 2, 1 + (2 * n) // 3, 1 + (5 * n) // 6, n + 1], False

    def deltas(preset, f):
        t = (f - 1) / n
        d = {nm: Vector((0, 0, 0)) for nm in names}
        if preset == "walk":
            stride, lift, bob, swing = 0.32 * k, 0.12 * k, 0.025 * k, 0.22 * k
            for nm, ph in (("foot_ik.L", t), ("foot_ik.R", t + 0.5)):
                ph = ph % 1.0
                lifted = lift * math.sin(math.pi * (ph - 0.5) * 2) if ph > 0.5 else 0.0
                d[nm] = forward * (stride * math.cos(2 * math.pi * ph)) + up * lifted
            d["torso"] = up * (-bob * math.cos(4 * math.pi * t))
            d["hand_ik.L"] = forward * (-swing * math.cos(2 * math.pi * t)) + up * d["torso"].z
            d["hand_ik.R"] = forward * (swing * math.cos(2 * math.pi * t)) + up * d["torso"].z
        elif preset == "idle":
            d["torso"] = up * (0.012 * k * math.sin(2 * math.pi * t))
            d["hand_ik.L"] = up * (0.01 * k * math.sin(2 * math.pi * t - 0.6))
            d["hand_ik.R"] = up * (0.01 * k * math.sin(2 * math.pi * t - 0.6))
        else:  # wave: raise the right hand, wave, lower
            raise_amt = min(1.0, max(0.0, math.sin(math.pi * min(1.0, t * 1.2)))) if t < 0.85 else 0.0
            wob = math.sin(2 * math.pi * t * 4) * 0.12 * k * raise_amt
            d["hand_ik.R"] = (up * 0.55 * k + forward * 0.1 * k + side * 0.25 * k) * raise_amt + side * wob
        return d

    keyframes, loop = frames_for(preset)
    for f in keyframes:
        d = deltas(preset, f)
        for nm in names:
            pb = rig.pose.bones[nm]
            pb.location = mats[nm] @ d[nm]
            pb.keyframe_insert("location", frame=f)
    for nm in names:
        rig.pose.bones[nm].location = (0, 0, 0)
    fcs = _fcurves(rig)
    for fc in fcs:
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
        if loop:
            fc.modifiers.new("CYCLES")
    scene.frame_start, scene.frame_end = 1, n
    scene.frame_set(1)
    _redraw_viewports()
    return {"preset": preset, "rig": rig.name, "frames": n, "fps": scene.render.fps, "loop": loop, "controls_keyed": names,
            "keyframes": len(keyframes), "curves": len(fcs)}



# ---- review gate and turntable: subject-independent quality checks and a showcase video -----------------------------

TYPE_SIZE = {"object": (0.01, 50.0), "character": (0.3, 3.0), "animal": (0.05, 5.0), "interior": (2.0, 15.0),
             "environment": (5.0, 3000.0), "animation": (0.01, 3000.0), "other": (0.001, 10000.0)}
TYPE_BUDGET = {"object": 500_000, "character": 800_000, "animal": 800_000, "interior": 1_500_000,
               "environment": 3_000_000, "animation": 1_500_000, "other": 1_000_000}
DEFAULT_NAME_RE = re.compile(r"^(Cube|Sphere|Cylinder|Cone|Plane|Torus|Circle|Icosphere|Suzanne|Grid|Monkey|Curve|Text|BezierCurve)(\.\d{3})?$")


class _Groups:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def _tri_count(ob, dg):
    try:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        n = sum(max(1, len(p.vertices) - 2) for p in me.polygons)
        ev.to_mesh_clear()
        return n
    except Exception:
        return 0


def cmd_review(a):
    """Subject-independent acceptance checks on the live scene. Each check is pass / warn / fail / info with a hint."""
    from mathutils import Vector
    kind = str(a.get("type") or "other")
    if kind not in TYPE_SIZE:
        raise ValueError(f"type must be one of {', '.join(TYPE_SIZE)}")
    scene = bpy.context.scene
    body = _body_objects()[:300]
    checks = []

    def add(cid, status, message, items=None, hint=None):
        c = {"id": cid, "status": status, "message": message}
        if items:
            c["items"] = items[:15]
            if len(items) > 15:
                c["more"] = len(items) - 15
        if hint:
            c["hint"] = hint
        checks.append(c)

    lights = [o.name for o in scene.objects if o.type == "LIGHT"]
    cam = scene.camera
    stats = {"objects": len(body), "triangles": 0, "size": None, "lights": len(lights), "camera": cam.name if cam else None}
    if not body:
        add("content", "fail", "The scene has no visible model objects.", hint="Build something first.")
        return _review_result(kind, checks, stats)
    dg = bpy.context.evaluated_depsgraph_get()
    boxes = []
    for o in body:
        corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
        boxes.append({"o": o, "min": [min(c[i] for c in corners) for i in range(3)], "max": [max(c[i] for c in corners) for i in range(3)]})
    omin = [min(b["min"][i] for b in boxes) for i in range(3)]
    omax = [max(b["max"][i] for b in boxes) for i in range(3)]
    size = [omax[i] - omin[i] for i in range(3)]
    diag = max(1e-6, (size[0] ** 2 + size[1] ** 2 + size[2] ** 2) ** 0.5)
    tol = diag * 0.01
    stats["size"] = [round(v, 3) for v in size]
    tris = sum(_tri_count(b["o"], dg) for b in boxes if b["o"].type == "MESH")
    stats["triangles"] = tris

    empties = [b["o"].name for b in boxes if b["o"].type == "MESH" and len(b["o"].data.vertices) == 0]
    if empties:
        add("empty_meshes", "fail", "Some mesh objects have no geometry.", empties, "Delete them or add geometry.")

    # scale sanity
    lo, hi = a.get("expected_size") or TYPE_SIZE[kind]
    biggest = max(size)
    if biggest < lo or biggest > hi:
        add("scale", "warn", f"Largest dimension is {biggest:.2f} m; for task type '{kind}' that is usually {lo}-{hi} m.", None,
            "Check units and scale (a door is about 2 m, a person about 1.7 m). Rescale the whole model, then apply scale.")
    else:
        add("scale", "pass", f"Size {stats['size']} m looks right for this task type ({kind}).")

    # connectivity: one body for characters/animals, grounded for interiors/environments
    n = len(boxes)
    use_ground = kind in ("interior", "environment")
    groups = _Groups(n + 1)
    for i in range(n):
        for j in range(i + 1, n):
            d = [max(boxes[i]["min"][k] - boxes[j]["max"][k], boxes[j]["min"][k] - boxes[i]["max"][k], 0.0) for k in range(3)]
            if (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5 <= tol:
                groups.join(i, j)
        if use_ground and boxes[i]["min"][2] <= omin[2] + tol:
            groups.join(i, n)
    if n > 1 and kind != "animation":
        if use_ground:
            floating = [boxes[i]["o"].name for i in range(n) if groups.find(i) != groups.find(n)]
            if floating:
                add("grounded", "fail" if len(floating) > max(2, n // 5) else "warn", f"{len(floating)} objects touch neither the ground nor another object.",
                    floating, "Snap them down onto the ground or the surface they should rest on.")
            else:
                add("grounded", "pass", "Everything rests on the ground or on something else.")
        else:
            comps = {}
            for i in range(n):
                comps.setdefault(groups.find(i), []).append(boxes[i]["o"].name)
            if len(comps) > 1:
                loose = [nm for names in sorted(comps.values(), key=len)[:-1] for nm in names]
                add("connected", "fail" if kind in ("character", "animal") else "warn",
                    f"The model is {len(comps)} separate pieces; the smaller groups touch nothing.", loose,
                    "Move these parts so they touch the main body (or join them), otherwise they float and will not follow a rig.")
            else:
                add("connected", "pass", "All parts touch each other.")

    # resting on the ground
    if kind in ("object", "character", "animal", "other"):
        height = max(size[2], 1e-6)
        if abs(omin[2]) > max(0.03 * height, 0.01):
            add("ground", "warn", f"The lowest point is at z = {omin[2]:.3f} m, not on the ground (z = 0).", None,
                "Move the whole model so it stands on z = 0.")
        else:
            add("ground", "pass", "The model stands on the ground (z = 0).")

    # materials and names
    bare = [b["o"].name for b in boxes if b["o"].type in ("MESH", "CURVE", "SURFACE", "FONT") and not any(sl.material for sl in b["o"].material_slots)]
    if bare:
        add("materials", "warn", f"{len(bare)} objects have no material (they will look grey).", bare, "Give each a named Principled BSDF material with the intended color.")
    else:
        add("materials", "pass", "Every object has a material.")
    default_named = [b["o"].name for b in boxes if DEFAULT_NAME_RE.match(b["o"].name)]
    if default_named:
        add("names", "warn", f"{len(default_named)} objects still have default names.", default_named, "Rename them (obj.name = ...) so later edits can find them.")
    else:
        add("names", "pass", "Objects have meaningful names.")

    # light and camera
    if not lights:
        add("lighting", "warn", "There is no light in the scene.", None, "Add a key light (and a fill or sun); a render without lights is dark.")
    else:
        add("lighting", "pass", f"{len(lights)} light(s).")
    if cam is None:
        add("camera", "warn", "There is no active camera.", None, "Add a camera, frame the subject, and set scene.camera.")
    else:
        from bpy_extras.object_utils import world_to_camera_view
        out = []
        for b in boxes:
            pts = [world_to_camera_view(scene, cam, b["o"].matrix_world @ Vector(c)) for c in b["o"].bound_box]
            if all(not (0 <= v.x <= 1 and 0 <= v.y <= 1) for v in pts):
                out.append(b["o"].name)
        if len(out) > max(1, n // 2):
            add("camera", "warn", f"The camera does not frame the model ({len(out)} of {n} objects are outside the shot).", out, "Move/rotate the camera or change its focal length.")
        else:
            add("camera", "pass", "The camera frames the model." + (f" ({len(out)} minor object(s) outside.)" if out else ""))

    # budget and modifiers
    budget = int(a.get("budget_tris") or TYPE_BUDGET[kind])
    if tris > budget * 3:
        add("budget", "fail", f"{tris:,} triangles is far above the budget of {budget:,}.", None, "Lower Subdivision levels, remove hidden detail, use instances for repeated objects.")
    elif tris > budget:
        add("budget", "warn", f"{tris:,} triangles is above the budget of {budget:,}.", None, "Reduce subdivision or use linked duplicates for repeated objects.")
    else:
        add("budget", "pass", f"{tris:,} triangles (budget {budget:,}).")
    heavy = [b["o"].name for b in boxes for m in b["o"].modifiers if m.type == "SUBSURF" and m.levels > 3]
    if heavy:
        add("modifiers", "warn", "Subdivision level above 3 in the viewport.", heavy, "Use level 1-2 in the viewport.")
    odd_scale = [b["o"].name for b in boxes if b["o"].type == "MESH" and any(abs(v - 1.0) > 1e-3 for v in b["o"].scale) and b["o"].modifiers]
    if odd_scale:
        add("transforms", "info", "Objects with modifiers have non-unit scale; modifiers and rigs behave better after Apply Scale.", odd_scale)

    # left/right symmetry (characters and animals)
    if kind in ("character", "animal"):
        names = {b["o"].name: b for b in boxes}
        cx0 = (omin[0] + omax[0]) / 2
        bad = []
        for name, b in names.items():
            for left, right in (("_L", "_R"), (".L", ".R"), ("_l", "_r"), (".l", ".r"), ("Left", "Right"), ("left", "right")):
                if left in name and name.replace(left, right, 1) in names:
                    o2 = names[name.replace(left, right, 1)]
                    s1 = [b["max"][i] - b["min"][i] for i in range(3)]
                    s2 = [o2["max"][i] - o2["min"][i] for i in range(3)]
                    c1 = (b["min"][0] + b["max"][0]) / 2 - cx0
                    c2 = (o2["min"][0] + o2["max"][0]) / 2 - cx0
                    if max(abs(s1[i] - s2[i]) for i in range(3)) > 0.1 * max(s1) or abs(c1 + c2) > 0.05 * diag:
                        bad.append(f"{name} / {o2['o'].name}")
        if bad:
            add("symmetry", "warn", "Some left/right pairs are not mirrored.", bad, "Mirror one side onto the other.")

    # animation
    animated = [o.name for o in scene.objects if _fcurves(o)]
    if kind == "animation" and not animated:
        add("animation", "fail", "This is an animation task but nothing has keyframes.", None, "Keyframe the moving objects or use live_animate.")
    elif animated:
        add("animation", "info", f"{len(animated)} animated object(s), frames {scene.frame_start}-{scene.frame_end} at {scene.render.fps} fps.", animated)
    return _review_result(kind, checks, stats)


def _review_result(kind, checks, stats):
    counts = {k: sum(1 for c in checks if c["status"] == k) for k in ("pass", "warn", "fail", "info")}
    return {"type": kind, "passed": counts["fail"] == 0, "counts": counts, "stats": stats, "checks": checks}


def cmd_turntable(a):
    """Render a showcase video: a temporary camera orbits the model once. The scene is restored afterwards."""
    import math
    from mathutils import Vector
    scene = bpy.context.scene
    body = _framing_objects()
    if not body:
        raise ValueError("Nothing to show: the scene has no visible model objects.")
    frames = max(24, min(int(a.get("frames") or 96), 360))
    corners = [o.matrix_world @ Vector(c) for o in body for c in o.bound_box]
    lo = Vector([min(c[i] for c in corners) for i in range(3)])
    hi = Vector([max(c[i] for c in corners) for i in range(3)])
    center = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 0.05)
    keep_cam, keep_range, keep_frame = scene.camera, (scene.frame_start, scene.frame_end), scene.frame_current
    made = []
    try:
        pivot = bpy.data.objects.new("RuXt_Turntable_Pivot", None)
        scene.collection.objects.link(pivot)
        pivot.location = center
        cam_data = bpy.data.cameras.new("RuXt_Turntable_Cam")
        cam_data.lens = 50
        cam = bpy.data.objects.new("RuXt_Turntable_Cam", cam_data)
        scene.collection.objects.link(cam)
        made = [pivot, cam]
        cam.parent = pivot
        cam.location = (0, -radius * 3.3, radius * 0.6)
        trk = cam.constraints.new("TRACK_TO")
        trk.target, trk.track_axis, trk.up_axis = pivot, "TRACK_NEGATIVE_Z", "UP_Y"
        pivot.rotation_euler = (0, 0, 0)
        pivot.keyframe_insert("rotation_euler", index=2, frame=1)
        pivot.rotation_euler = (0, 0, math.radians(360))
        pivot.keyframe_insert("rotation_euler", index=2, frame=frames + 1)
        for fc in _fcurves(pivot):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
        scene.camera = cam
        scene.frame_start, scene.frame_end = 1, frames
        return cmd_playblast({"path": a.get("path"), "view": "camera", "width": a.get("width") or 960, "start": 1, "end": frames})
    finally:
        scene.camera = keep_cam
        scene.frame_start, scene.frame_end = keep_range
        for ob in made:
            data = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if data is not None and data.users == 0 and isinstance(data, bpy.types.Camera):
                bpy.data.cameras.remove(data)
        scene.frame_set(keep_frame)
        _redraw_viewports()



# ---- environment toolkit: terrain, scatter, lighting presets, camera framing, snapping to the ground ---------------

def _clamp(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _lin(hexcolor):
    """'#rrggbb' (sRGB) -> linear RGBA tuple for shader inputs."""
    h = hexcolor.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    c = [(x / 12.92) if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return (c[0], c[1], c[2], 1.0)


def _collection(name):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def _move_to_collection(ob, col):
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    col.objects.link(ob)


def _smoothstep(e0, e1, x):
    if e1 <= e0:
        return 1.0 if x >= e1 else 0.0
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


TERRAIN_PALETTES = {  # (position 0..1 of the terrain's height range, color)
    "grass": [(0.0, "#2f5a2a"), (0.45, "#5b8f3a"), (0.75, "#7a6a55"), (1.0, "#d8d8d8")],
    "island": [(0.0, "#2f4b5c"), (0.25, "#6f8a8f"), (0.38, "#d8c58f"), (0.46, "#6aa04a"), (0.8, "#4d7f3a"), (1.0, "#7a756b")],
    "desert": [(0.0, "#c79b5a"), (0.6, "#e0b878"), (1.0, "#b98a52")],
    "snow": [(0.0, "#9fb2c4"), (0.5, "#e7eef5"), (1.0, "#ffffff")],
    "rock": [(0.0, "#4a463f"), (0.6, "#7a7468"), (1.0, "#a39d90")],
}


def _terrain_material(name, palette, zmin, zmax):
    stops = TERRAIN_PALETTES.get(palette, TERRAIN_PALETTES["grass"])
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    rng = nt.nodes.new("ShaderNodeMapRange")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    rng.inputs["From Min"].default_value = zmin
    rng.inputs["From Max"].default_value = max(zmax, zmin + 0.01)
    rng.clamp = True
    els = ramp.color_ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    for i, (pos, col) in enumerate(stops):
        el = els[0] if i == 0 else els.new(pos)
        el.position = pos
        el.color = _lin(col)
    bsdf.inputs["Roughness"].default_value = 0.9
    nt.links.new(geo.outputs["Position"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], rng.inputs["Value"])
    nt.links.new(rng.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    mid = stops[len(stops) // 2][1]
    mat.diffuse_color = _lin(mid)
    return mat


def cmd_terrain(a):
    """Ground made from a displaced grid (fractal noise): size, height, seed, flat building area, island falloff, water."""
    import bmesh
    from mathutils import noise, Vector
    size = _clamp(a.get("size"), 5, 5000, 100.0)
    res = int(_clamp(a.get("resolution"), 8, 256, 96))
    height = _clamp(a.get("height"), 0, size, size * 0.06)
    seed = int(_clamp(a.get("seed"), 0, 100000, 1))
    scale = _clamp(a.get("noise_scale"), 1, size * 4, size * 0.3)
    flat = _clamp(a.get("flat_radius"), 0, size, 0.0)
    plateau = _clamp(a.get("flat_height"), -size, size, height * 0.3)
    island = bool(a.get("island"))
    palette = str(a.get("palette") or ("island" if island else "grass"))
    if palette not in TERRAIN_PALETTES:
        raise ValueError(f"palette must be one of {', '.join(TERRAIN_PALETTES)}")
    name = str(a.get("name") or "Terrain")[:60]
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=res, y_segments=res, size=size / 2.0)
    noise.seed_set(seed)
    half = size / 2.0
    for v in bm.verts:
        x, y = v.co.x, v.co.y
        n = noise.fractal(Vector((x / scale + seed * 13.7, y / scale + seed * 7.3, 0.0)), 0.5, 2.0, 5)
        z = (n + 0.1) * height
        if island:
            d = (x * x + y * y) ** 0.5 / half
            mask = 1.0 - _smoothstep(0.45, 0.95, d)
            z = z * mask + (mask - 1.0) * height * 0.9 + height * 0.25 * mask
        if flat > 0:  # blend towards a plateau (above sea level), not towards z = 0
            d = (x * x + y * y) ** 0.5
            t = _smoothstep(flat, flat * 1.7, d)
            z = plateau * (1.0 - t) + z * t
        v.co.z = z
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for poly in me.polygons:
        poly.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    _collection("Ground").objects.link(ob)
    zs = [v.co.z for v in me.vertices]
    zmin, zmax = min(zs), max(zs)
    ob.data.materials.append(_terrain_material(f"{name}_Mat", palette, zmin, zmax))
    result = {"terrain": ob.name, "size": size, "vertices": len(me.vertices), "z_range": [round(zmin, 3), round(zmax, 3)], "palette": palette}
    water = a.get("water_level")
    if water is not None:
        wz = _clamp(water, zmin - size, zmax + size, 0.0)
        wm = bpy.data.meshes.new(f"{name}_Water")
        wbm = bmesh.new()
        bmesh.ops.create_grid(wbm, x_segments=1, y_segments=1, size=size * 4.0)  # far larger than the land: the sea runs to the horizon
        wbm.to_mesh(wm)
        wbm.free()
        wob = bpy.data.objects.new(f"{name}_Water", wm)
        wob.location.z = wz
        wob["ruxt_infinite"] = True  # left out of framing (views, camera, lighting bounds)
        _collection("Ground").objects.link(wob)
        mat = bpy.data.materials.get("Water") or bpy.data.materials.new("Water")
        mat.use_nodes = True
        b = mat.node_tree.nodes.get("Principled BSDF")
        if b is not None:
            b.inputs["Base Color"].default_value = _lin("#1d5f8a")
            b.inputs["Roughness"].default_value = 0.18
        mat.diffuse_color = _lin("#1d5f8a")
        wob.data.materials.append(mat)
        result["water"] = wob.name
        result["water_level"] = round(wz, 3)
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    return result


def _ground_hit(target, x, y, dg, top):
    """(z, normal) of the target surface below (x, y), or None."""
    inv = target.matrix_world.inverted()
    from mathutils import Vector
    origin = inv @ Vector((x, y, top))
    direction = (inv.to_3x3() @ Vector((0, 0, -1))).normalized()
    ok, loc, nrm, _idx = target.ray_cast(origin, direction, depsgraph=dg)
    if not ok:
        return None
    world = target.matrix_world @ loc
    n = (target.matrix_world.to_3x3() @ nrm).normalized()
    return world.z, n


def _local_bottom(ob):
    return min(c[2] for c in ob.bound_box)


def _copy_tree(src, collection, parent=None):
    """Linked copy of an object and its children (mesh data is shared, so thousands of copies stay cheap)."""
    new = src.copy()
    collection.objects.link(new)
    if parent is not None:
        new.parent = parent
        new.matrix_parent_inverse = src.matrix_parent_inverse.copy()
    for child in src.children:
        _copy_tree(child, collection, new)
    return new


def _family_bbox(ob):
    from mathutils import Vector
    pts = []
    stack = [ob]
    while stack:
        o = stack.pop()
        if o.type in BODY_TYPES:
            pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
        stack += list(o.children)
    return pts


def cmd_scatter(a):
    """Place many linked copies of one or more source objects on a surface, with slope, spacing and keep-out rules."""
    import math
    import random
    from mathutils import Euler, Quaternion, Vector
    names = a.get("sources") or []
    sources = [bpy.data.objects.get(str(n)) for n in names]
    if not sources or any(o is None for o in sources):
        missing = [str(n) for n, o in zip(names, sources) if o is None]
        raise ValueError(f"source object(s) not found: {missing or names}")
    target = bpy.data.objects.get(str(a.get("target") or "Terrain"))
    if target is None or target.type != "MESH":
        raise ValueError(f"target surface {a.get('target') or 'Terrain'!r} was not found (it must be a mesh object)")
    count = int(_clamp(a.get("count"), 1, 3000, 50))
    rng = random.Random(int(_clamp(a.get("seed"), 0, 10**6, 1)))
    smin, smax = _clamp(a.get("min_scale"), 0.05, 50, 0.8), _clamp(a.get("max_scale"), 0.05, 50, 1.2)
    if smax < smin:
        smin, smax = smax, smin
    max_slope = _clamp(a.get("max_slope_deg"), 0, 90, 35.0)
    min_dist = _clamp(a.get("min_distance"), 0, 500, 0.0)
    align = _clamp(a.get("align_to_normal"), 0, 1, 0.0)
    sink = _clamp(a.get("sink"), 0, 0.5, 0.0)
    rot_random = bool(a.get("random_rotation", True))
    min_z = a.get("min_height")
    max_z = a.get("max_height")
    avoid = [bpy.data.objects.get(str(n)) for n in (a.get("avoid") or [])]
    avoid_margin = _clamp(a.get("avoid_margin"), 0, 100, 1.0)
    keepout = []
    for o in avoid:
        if o is not None:
            pts = _family_bbox(o)
            if pts:
                keepout.append((min(p.x for p in pts) - avoid_margin, max(p.x for p in pts) + avoid_margin,
                                min(p.y for p in pts) - avoid_margin, max(p.y for p in pts) + avoid_margin))
    tcorners = [target.matrix_world @ Vector(c) for c in target.bound_box]
    x0, x1 = min(c.x for c in tcorners), max(c.x for c in tcorners)
    y0, y1 = min(c.y for c in tcorners), max(c.y for c in tcorners)
    top = max(c.z for c in tcorners) + 10.0
    area = a.get("area")  # [cx, cy, radius] restricts the placement to a disc
    if isinstance(area, list) and len(area) == 3:
        cx, cy, rad = (float(v) for v in area)
    else:
        cx = cy = rad = None
    col = _collection(str(a.get("collection") or f"Scatter_{sources[0].name}")[:60])
    dg = bpy.context.evaluated_depsgraph_get()
    placed, pts_xy = [], []
    stats = {"slope": 0, "spacing": 0, "keepout": 0, "no_surface": 0, "height": 0}
    grid = {}
    cell = max(min_dist, 0.001)

    def too_close(x, y):
        if min_dist <= 0:
            return False
        gx, gy = int(x // cell), int(y // cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for (px, py) in grid.get((gx + dx, gy + dy), ()):
                    if (px - x) ** 2 + (py - y) ** 2 < min_dist ** 2:
                        return True
        return False

    attempts = 0
    while len(placed) < count and attempts < count * 40:
        attempts += 1
        if rad is not None:
            ang, r = rng.random() * math.tau, rad * math.sqrt(rng.random())
            x, y = cx + r * math.cos(ang), cy + r * math.sin(ang)
        else:
            x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        if any(k[0] <= x <= k[1] and k[2] <= y <= k[3] for k in keepout):
            stats["keepout"] += 1
            continue
        hit = _ground_hit(target, x, y, dg, top)
        if hit is None:
            stats["no_surface"] += 1
            continue
        z, nrm = hit
        if (min_z is not None and z < float(min_z)) or (max_z is not None and z > float(max_z)):
            stats["height"] += 1
            continue
        if math.degrees(math.acos(max(-1.0, min(1.0, nrm.z)))) > max_slope:
            stats["slope"] += 1
            continue
        if too_close(x, y):
            stats["spacing"] += 1
            continue
        src = rng.choice(sources)
        inst = _copy_tree(src, col)
        k = rng.uniform(smin, smax)
        inst.scale = (src.scale[0] * k, src.scale[1] * k, src.scale[2] * k)
        yaw = rng.random() * math.tau if rot_random else 0.0
        tilt = Quaternion()
        if align > 0:
            tilt = Quaternion().slerp(Vector((0, 0, 1)).rotation_difference(nrm), align)
        quat = tilt @ Quaternion((0, 0, 1), yaw)
        inst.rotation_euler = quat.to_euler()
        lift = -_local_bottom(src) * inst.scale[2] - sink * (src.dimensions.z * k)
        inst.location = (x, y, z + lift)
        placed.append(inst.name)
        grid.setdefault((int(x // cell), int(y // cell)), []).append((x, y))
    dg_tris = 0
    try:
        ev = sources[0].evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        dg_tris = sum(max(1, len(p.vertices) - 2) for p in me.polygons) * len(placed)
        ev.to_mesh_clear()
    except Exception:
        pass
    if a.get("hide_source"):
        stack = list(sources)
        while stack:  # children too, otherwise a hidden tree leaves its crown floating in the scene
            o = stack.pop()
            o.hide_set(True)
            stack += list(o.children)
    return {"placed": len(placed), "requested": count, "collection": col.name, "rejected": stats, "approx_triangles_added": dg_tris,
            "note": None if len(placed) == count else "Fewer than requested: the rules (slope, spacing, keep-out, height) left no room."}


def cmd_snap_to_ground(a):
    """Drop objects straight down so their lowest point rests on a surface (or on z = 0 without a target)."""
    from mathutils import Vector
    names = a.get("objects") or []
    target = bpy.data.objects.get(str(a["target"])) if a.get("target") else None
    if a.get("target") and (target is None or target.type != "MESH"):
        raise ValueError(f"target surface {a.get('target')!r} was not found")
    offset = _clamp(a.get("offset"), -100, 100, 0.0)
    dg = bpy.context.evaluated_depsgraph_get()
    done, skipped = [], []
    for n in names:
        ob = bpy.data.objects.get(str(n))
        if ob is None:
            skipped.append({"name": n, "reason": "not found"})
            continue
        pts = _family_bbox(ob)
        if not pts:
            skipped.append({"name": n, "reason": "no geometry"})
            continue
        low = min(p.z for p in pts)
        cx = sum(p.x for p in pts) / len(pts)
        cy = sum(p.y for p in pts) / len(pts)
        if target is None:
            ground = 0.0
        else:
            hit = _ground_hit(target, cx, cy, dg, max(p.z for p in pts) + 1000.0)
            if hit is None:
                skipped.append({"name": n, "reason": "no surface below it"})
                continue
            ground = hit[0]
        ob.location.z += ground + offset - low
        done.append({"name": ob.name, "moved_z": round(ground + offset - low, 4)})
    bpy.context.view_layer.update()
    return {"snapped": done, "skipped": skipped}


def _scene_bounds():
    from mathutils import Vector
    body = _framing_objects()
    if not body:
        return Vector((0, 0, 0)), 5.0, Vector((0, 0, 0)), Vector((0, 0, 0))
    pts = [o.matrix_world @ Vector(c) for o in body for c in o.bound_box]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    return (lo + hi) / 2, max((hi - lo).length / 2, 0.5), lo, hi


def _make_light(name, kind, energy, color, location, target, size=None, shape=None):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    data.color = color
    if size is not None and kind == "AREA":
        data.size = size
    if kind == "SUN" and size is not None:
        data.angle = size
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = location
    direction = (target - ob.location)
    ob.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return ob


def _world(name, color, strength, sky=None):
    w = bpy.data.worlds.get(name) or bpy.data.worlds.new(name)
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = strength
    if sky:
        node = nt.nodes.new("ShaderNodeTexSky")
        for key, val in sky.items():
            if hasattr(node, key):
                setattr(node, key, val)
        nt.links.new(node.outputs["Color"], bg.inputs["Color"])
    else:
        bg.inputs["Color"].default_value = color
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    bpy.context.scene.world = w
    return w


LIGHT_PRESETS = ("studio", "outdoor_day", "golden_hour", "night", "interior")


def cmd_lighting(a):
    """One-call lighting + world for common looks. Earlier RuXt lights are replaced, the user's own lights are left alone."""
    import math
    from mathutils import Vector
    preset = str(a.get("preset") or "")
    if preset not in LIGHT_PRESETS:
        raise ValueError(f"preset must be one of {', '.join(LIGHT_PRESETS)}")
    k = _clamp(a.get("strength"), 0.1, 5.0, 1.0)
    for o in [o for o in bpy.data.objects if o.name.startswith("RuXt_Light")]:
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.lights.remove(data)
    center, radius, lo, hi = _scene_bounds()
    dist = max(radius * 3.0, 4.0)
    energy_scale = max(0.5, (radius * radius) / 9.0)
    made = []
    # Light over the camera's shoulder (not into the lens): azimuths are measured from -Y toward +X
    cam = bpy.context.scene.camera
    base_az = math.degrees(math.atan2(cam.location.x - center.x, -(cam.location.y - center.y))) if cam is not None else 0.0
    sun_az = base_az - 45.0 if cam is not None else 135.0

    def sun(name, elevation, azimuth, energy, color, angle=0.01):
        el, az = math.radians(elevation), math.radians(azimuth)
        pos = center + Vector((math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), math.sin(el))) * dist
        return _make_light(name, "SUN", energy, color, pos, center, size=angle)

    if preset == "studio":
        _world("RuXt_World", (0.05, 0.05, 0.055, 1), 1.0)
        for nm, az, el, en, col in (("RuXt_Light_Key", base_az - 40, 40, 900 * energy_scale * k, (1.0, 0.97, 0.92)),
                                    ("RuXt_Light_Fill", base_az + 50, 20, 300 * energy_scale * k, (0.85, 0.9, 1.0)),
                                    ("RuXt_Light_Rim", base_az + 160, 35, 600 * energy_scale * k, (1.0, 1.0, 1.0))):
            a_, e_ = math.radians(az), math.radians(el)
            pos = center + Vector((math.cos(e_) * math.sin(a_), -math.cos(e_) * math.cos(a_), math.sin(e_))) * dist
            made.append(_make_light(nm, "AREA", en, col, pos, center, size=max(radius, 1.0)).name)
    elif preset in ("outdoor_day", "golden_hour"):
        golden = preset == "golden_hour"
        elev, az = (10.0 if golden else 50.0), sun_az
        color = (1.0, 0.62, 0.35) if golden else (1.0, 0.96, 0.9)
        made.append(sun("RuXt_Light_Sun", elev, az, (2.5 if golden else 3.0) * k, color, 0.02).name)
        # the sky's sun must sit where the lamp is: Blender's sky sun direction is (sin(rot), cos(rot)) in XY, our lamp is (sin(az), -cos(az))
        _world("RuXt_World", (0.5, 0.6, 0.8, 1), 0.7 if golden else 1.0,
               sky={"sun_elevation": math.radians(elev), "sun_rotation": math.radians(180.0 - az), "sun_intensity": 0.8})
    elif preset == "night":
        made.append(sun("RuXt_Light_Moon", 35.0, sun_az + 60.0, 0.4 * k, (0.6, 0.7, 1.0), 0.02).name)
        _world("RuXt_World", (0.01, 0.015, 0.04, 1), 0.3)
    else:  # interior: ceiling panel + two soft corner fills, neutral world
        width, depth = hi.x - lo.x, hi.y - lo.y
        ceiling = hi.z
        made.append(_make_light("RuXt_Light_Ceiling", "AREA", 500 * k * max(1.0, width * depth / 12.0), (1.0, 0.95, 0.85),
                                Vector((center.x, center.y, ceiling - 0.1)), Vector((center.x, center.y, lo.z)), size=max(0.5, min(width, depth) * 0.5)).name)
        for i, sx in enumerate((-1, 1)):
            pos = Vector((center.x + sx * width * 0.35, center.y + depth * 0.35, lo.z + (hi.z - lo.z) * 0.6))
            made.append(_make_light(f"RuXt_Light_Fill_{i+1}", "AREA", 120 * k * max(1.0, width * depth / 12.0), (1.0, 0.98, 0.95), pos, center, size=1.0).name)
        _world("RuXt_World", (0.12, 0.12, 0.13, 1), 0.6)
    _redraw_viewports()
    return {"preset": preset, "lights": made, "world": "RuXt_World", "strength": k}


CAMERA_SHOTS = {  # azimuth (deg from -Y toward +X), elevation (deg), distance factor
    "hero": (35, 22, 1.0), "front": (0, 8, 1.0), "side": (90, 8, 1.0), "back": (180, 10, 1.0), "top": (0, 80, 1.1),
    "wide": (30, 14, 1.5), "closeup": (25, 12, 0.55),
}


def cmd_camera_frame(a):
    """Place (or move) the scene camera so the subjects fill the frame nicely. Makes it the active camera."""
    import math
    from mathutils import Vector
    shot = str(a.get("shot") or "hero")
    if shot not in CAMERA_SHOTS:
        raise ValueError(f"shot must be one of {', '.join(CAMERA_SHOTS)}")
    scene = bpy.context.scene
    names = a.get("subjects") or []
    if names:
        objs, missing = [], []
        for n in names:
            ob, col = bpy.data.objects.get(str(n)), bpy.data.collections.get(str(n))
            if ob is not None:
                objs.append(ob)
            elif col is not None:  # a collection name frames everything in it
                objs += [o for o in col.all_objects if o.parent is None or o.parent.name not in col.all_objects]
            else:
                missing.append(str(n))
        if missing:
            raise ValueError(f"subject(s) not found (object or collection names): {missing}")
        pts = [p for o in objs for p in _family_bbox(o)]
        if not pts:
            raise ValueError("The subjects have no geometry to frame.")
        lo = Vector([min(p[i] for p in pts) for i in range(3)])
        hi = Vector([max(p[i] for p in pts) for i in range(3)])
        center, radius = (lo + hi) / 2, max((hi - lo).length / 2, 0.05)
    else:
        center, radius, lo, hi = _scene_bounds()
    lens = _clamp(a.get("focal_length"), 10, 300, 40.0)
    margin = _clamp(a.get("margin"), 1.0, 3.0, 1.15)
    cam = scene.camera if (scene.camera is not None and a.get("reuse", True)) else None
    if cam is None:
        data = bpy.data.cameras.new("Camera_Main")
        cam = bpy.data.objects.new("Camera_Main", data)
        scene.collection.objects.link(cam)
    cam.data.lens = lens
    r = scene.render
    aspect = r.resolution_x / max(1, r.resolution_y)
    sensor = cam.data.sensor_width
    az, el, factor = CAMERA_SHOTS[shot]
    azr, elr = math.radians(az), math.radians(el)
    to_cam = Vector((math.sin(azr) * math.cos(elr), -math.cos(azr) * math.cos(elr), math.sin(elr))).normalized()
    forward = -to_cam
    world_up = Vector((0, 1, 0)) if abs(forward.z) > 0.98 else Vector((0, 0, 1))
    right = forward.cross(world_up).normalized()
    up_cam = right.cross(forward).normalized()
    sx, sy = (sensor, sensor / aspect) if aspect >= 1 else (sensor * aspect, sensor)
    tan_h, tan_v = sx / (2 * lens), sy / (2 * lens)
    need = radius * 0.5
    for cx in (lo.x, hi.x):
        for cy in (lo.y, hi.y):
            for cz in (lo.z, hi.z):
                r_ = Vector((cx, cy, cz)) - center
                cf = r_.dot(forward)
                need = max(need, abs(r_.dot(right)) / tan_h - cf, abs(r_.dot(up_cam)) / tan_v - cf)
    dist = need * margin * factor
    cam.location = center + to_cam * dist
    for c in [c for c in cam.constraints if c.type == "TRACK_TO"]:
        cam.constraints.remove(c)
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_end = max(cam.data.clip_end, dist * 4)
    if a.get("thirds"):
        cam.data.shift_x, cam.data.shift_y = -0.08, -0.04
    else:
        cam.data.shift_x = cam.data.shift_y = 0.0
    if a.get("depth_of_field"):
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = dist
        cam.data.dof.aperture_fstop = 5.6
    scene.camera = cam
    _redraw_viewports()
    return {"camera": cam.name, "shot": shot, "distance": round(dist, 2), "location": _vec(cam.location), "focal_length": lens,
            "framed": [round(v, 2) for v in (hi - lo)]}


COMMANDS = {
    "ping": cmd_ping, "scene_info": cmd_scene_info, "object_info": cmd_object_info,
    "screenshot": cmd_screenshot, "execute_code": cmd_execute_code, "render": cmd_render,
    "save": cmd_save, "terrain": cmd_terrain, "scatter": cmd_scatter, "snap_to_ground": cmd_snap_to_ground, "lighting": cmd_lighting, "camera_frame": cmd_camera_frame, "review": cmd_review, "turntable": cmd_turntable, "set_frame": cmd_set_frame, "animation_info": cmd_animation_info, "play": cmd_play, "filmstrip": cmd_filmstrip, "playblast": cmd_playblast, "rig_human": cmd_rig_human, "metarig_joints": cmd_metarig_joints, "animate": cmd_animate, "capture": cmd_capture, "inspect": cmd_inspect, "shading": cmd_shading, "open": cmd_open, "export": cmd_export, "import": cmd_import,
}


def dispatch(cmd, args):
    """Run one command. Pure function of (cmd, args); the caller decides which thread it runs on."""
    fn = COMMANDS.get(cmd)
    if fn is None:
        raise ValueError(f"Unknown command {cmd!r}. Known: {', '.join(sorted(COMMANDS))}")
    return fn(args if isinstance(args, dict) else {})


# ---------------------------------------------------------------------------------------------
# Socket server (background thread) + main-thread executor
# ---------------------------------------------------------------------------------------------

def _process_jobs():
    """bpy.app.timers callback: run queued commands on the main thread."""
    try:
        for _ in range(8):
            job = _jobs.get_nowait()
            try:
                job["result"] = {"ok": True, "result": dispatch(job["cmd"], job["args"])}
            except BaseException as exc:
                job["result"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            job["done"].set()
    except queue.Empty:
        pass
    return None if _state["stop"] else 0.05


def _handle_line(raw):
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid JSON"}
    if not isinstance(msg, dict):
        return {"ok": False, "error": "request must be a JSON object"}
    reply = {"id": msg.get("id")}
    if not secrets.compare_digest(str(msg.get("token", "")), _state["token"] or "!"):
        return {**reply, "ok": False, "error": "unauthorized"}
    if msg.get("cmd") == "steps":  # no bpy involved: answer at once even while a script is running
        return {**reply, "ok": True, "result": steps_snapshot()}
    job = {"cmd": msg.get("cmd"), "args": msg.get("args") or {}, "done": threading.Event(), "result": None}
    _jobs.put(job)
    if not job["done"].wait(COMMAND_TIMEOUT):
        return {**reply, "ok": False, "error": "timed out waiting for Blender's main thread"}
    return {**reply, **job["result"]}


def _serve_client(conn):
    with conn:
        conn.settimeout(1.0)
        buf = b""
        while not _state["stop"]:
            try:
                chunk = conn.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            if len(buf) > MAX_LINE and b"\n" not in buf:
                return
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip():
                    out = json.dumps(_handle_line(line.decode("utf-8", "replace"))) + "\n"
                    try:
                        conn.sendall(out.encode("utf-8"))
                    except OSError:
                        return


def _accept_loop(server):
    server.settimeout(0.5)
    while not _state["stop"]:
        try:
            conn, _addr = server.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        threading.Thread(target=_serve_client, args=(conn,), daemon=True).start()


def _write_bridge_file():
    BRIDGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    BRIDGE_FILE.write_text(json.dumps({
        "host": HOST, "port": _state["port"], "token": _state["token"], "pid": os.getpid(),
        "blender_version": ".".join(str(x) for x in bpy.app.version),
    }), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(BRIDGE_FILE, 0o600)


def start(port=DEFAULT_PORT):
    if _state["server"] is not None:
        return _state["port"]
    server = None
    for p in range(port, port + PORT_TRIES):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((HOST, p))
            server = s
            break
        except OSError:
            s.close()
    if server is None:
        raise RuntimeError(f"No free port in {port}-{port + PORT_TRIES - 1}")
    server.listen(4)
    _state.update(server=server, port=server.getsockname()[1], token=secrets.token_urlsafe(24), stop=False)
    _state["thread"] = threading.Thread(target=_accept_loop, args=(server,), daemon=True)
    _state["thread"].start()
    bpy.app.timers.register(_process_jobs, first_interval=0.05, persistent=True)
    _write_bridge_file()
    atexit.register(stop)  # closing Blender must not leave a stale bridge file behind
    print(f"[RuXt] Blender bridge listening on {HOST}:{_state['port']}")
    return _state["port"]


def stop():
    _state["stop"] = True
    server, _state["server"] = _state["server"], None
    if server:
        with contextlib.suppress(OSError):
            server.close()
    with contextlib.suppress(Exception):
        if bpy.app.timers.is_registered(_process_jobs):
            bpy.app.timers.unregister(_process_jobs)
    with contextlib.suppress(OSError):
        BRIDGE_FILE.unlink()
    _state.update(token=None, port=None)


# ---------------------------------------------------------------------------------------------
# Blender UI + registration
# ---------------------------------------------------------------------------------------------

if bpy is not None:
    class RUXT_OT_toggle(bpy.types.Operator):
        bl_idname = "ruxt.toggle_bridge"
        bl_label = "Start / stop RuXt bridge"

        def execute(self, _context):
            if _state["server"] is None:
                start()
            else:
                stop()
            return {"FINISHED"}

    class RUXT_PT_panel(bpy.types.Panel):
        bl_label = "RuXt Agent Bridge"
        bl_idname = "RUXT_PT_panel"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "RuXt"

        def draw(self, _context):
            col = self.layout.column()
            running = _state["server"] is not None
            col.label(text=f"Listening on 127.0.0.1:{_state['port']}" if running else "Bridge stopped")
            col.operator("ruxt.toggle_bridge", text="Stop bridge" if running else "Start bridge")

    _CLASSES = (RUXT_OT_toggle, RUXT_PT_panel)

    def register():
        for c in _CLASSES:
            bpy.utils.register_class(c)

    def unregister():
        stop()
        for c in reversed(_CLASSES):
            bpy.utils.unregister_class(c)


def _fresh_start():
    """Launched by the agent for a new design: replace the startup scene (and the splash screen that covers
    the viewport) with an empty one. Reloading the startup file closes every popup; it keeps user preferences."""
    try:
        bpy.ops.wm.read_homefile(use_empty=True)
        _set_shading_everywhere("MATERIAL")  # colours the agent assigns show up while the user watches
    except Exception as exc:
        print(f"[RuXt] could not reset the startup scene: {exc}")
    return None


if __name__ == "__main__" and bpy is not None:  # blender --python ruxt_blender_addon.py
    register()
    start()
    if "--ruxt-fresh" in sys.argv:
        bpy.app.timers.register(_fresh_start, first_interval=1.5, persistent=True)
