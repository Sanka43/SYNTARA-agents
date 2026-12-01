"""Live Blender tools for Omer Balika.

The headless tools in blender_server.py start a fresh `blender --background` per call. These tools instead talk
to ONE running, visible Blender (started with addon/ruxt_blender_addon.py) over a localhost socket, so the user
watches the scene being built, and Omer can read what the user changed by hand.

Security: the add-on listens on 127.0.0.1 only and every request carries a random token that the add-on writes to
~/.ruxt/blender_bridge.json. Scripts run through live_run_script may only write inside the project folder (the
add-on enforces that with a scoped guard); the paths of previews and saves are computed here, never taken raw
from the model.
"""

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path

from ruxt_mcp_base import ToolError, bounded_int

HERE = Path(__file__).resolve().parent
ADDON = HERE.parent / "addon" / "ruxt_blender_addon.py"
MAX_SCRIPT_BYTES = 200_000
MP4_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,100}\.mp4$")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def bridge_file():
    return Path(os.environ.get("RUXT_BRIDGE_FILE") or (Path.home() / ".ruxt" / "blender_bridge.json"))


class BridgeError(ToolError):
    """Blender is not reachable or refused the command."""


def read_bridge():
    path = bridge_file()
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        port = int(info["port"])
        token = str(info["token"])
    except (OSError, ValueError, KeyError, TypeError):
        raise BridgeError("No live Blender session. Call live_start first.")
    if str(info.get("host", "127.0.0.1")) not in LOCAL_HOSTS or not 1 <= port <= 65535:
        raise BridgeError("The bridge file does not point at a local Blender; refusing to connect.")
    return "127.0.0.1", port, token


def bridge_call(cmd, args=None, timeout=60):
    """Send one command to the live Blender and return its result dict."""
    host, port, token = read_bridge()
    request = json.dumps({"id": secrets.token_hex(4), "token": token, "cmd": cmd, "args": args or {}}) + "\n"
    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.settimeout(timeout)
            sock.sendall(request.encode("utf-8"))
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    raise BridgeError("Blender closed the connection.")
                buf += chunk
    except socket.timeout:
        raise BridgeError(f"Blender did not answer within {timeout}s (it may be busy or showing a dialog).")
    except OSError:
        raise BridgeError("Blender is not reachable (closed or bridge stopped). Call live_start.")
    reply = json.loads(buf.split(b"\n", 1)[0].decode("utf-8", "replace"))
    if not reply.get("ok"):
        raise ToolError(f"Blender: {reply.get('error', 'command failed')}")
    return reply["result"]


def is_alive():
    try:
        return bridge_call("ping", timeout=5)
    except ToolError:
        return None


def register(server, workspace, blend_file, require_blender, png_name_re, pid_schema, file_schema):
    """Add the live_* tools to `server`."""

    @server.tool(
        "live_start",
        "Open a visible Blender window with the RuXt bridge enabled (or reuse one that is already running). "
        "Optionally open a .blend from a project. Call this once before any other live_* tool.",
        {"project_id": pid_schema, "file": {**file_schema, "description": "Optional .blend in the project to open"}},
    )
    def live_start(args):
        info = is_alive()
        if info:
            return {"ok": True, "already_running": True, **info}
        exe = require_blender()
        if not ADDON.is_file():
            raise ToolError("The Blender add-on file is missing from the agent package.")
        cmd = [exe]
        if args.get("file"):
            cmd.append(str(blend_file(args.get("project_id"), args.get("file"))))
        cmd += ["--python", str(ADDON)]
        if not args.get("file"):
            cmd += ["--", "--ruxt-fresh"]  # new design: start from an empty scene instead of the splash + default cube
        bridge_file().unlink(missing_ok=True)  # a stale file from a crashed session must not be trusted
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
        subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 90
        while time.time() < deadline:
            time.sleep(1.0)
            info = is_alive()
            if info:
                return {"ok": True, "already_running": False, **info}
        raise ToolError("Blender started but the bridge did not come up within 90s. Check for a Blender startup dialog.")

    @server.tool("live_status", "Is a live Blender session connected? Returns the Blender version and open file.")
    def live_status(_args):
        info = is_alive()
        if not info:
            return {"ok": True, "connected": False, "hint": "Call live_start.", "_soft": True}
        return {"ok": True, "connected": True, **info}

    @server.tool("live_scene_info",
                 "Read the current live scene: objects (transforms, materials, modifiers), selection, collections, render settings. "
                 "Includes changes the user made by hand.",
                 {"max_objects": {"type": "integer", "description": "1-1000, default 200"}})
    def live_scene_info(args):
        n = bounded_int(args.get("max_objects"), 200, 1, 1000, "max_objects")
        return {"ok": True, "scene": bridge_call("scene_info", {"max_objects": n})}

    @server.tool("live_object_info", "Details of one object in the live scene (dimensions, mesh stats, light/camera data).",
                 {"name": {"type": "string", "description": "Exact object name"}}, ["name"])
    def live_object_info(args):
        name = args.get("name")
        if not isinstance(name, str) or not name or len(name) > 200:
            raise ToolError("name must be an object name.")
        return {"ok": True, "object": bridge_call("object_info", {"name": name})}

    @server.tool(
        "live_run_script",
        "Run Blender Python (bpy) in the LIVE session as ONE visible build step. The user watches the model grow: the Blender status bar "
        "shows the step title, the objects this step created get highlighted, the view keeps the whole model in frame, and a snapshot "
        "appears in the RuXt build timeline. Build in many small steps (one body part or one concern per call, e.g. 'Body', 'Head', "
        "'Beak', 'Wings'), each with a short human `step` title, and say one line in chat before each step. Changes can be undone with "
        "Ctrl+Z. Scripts may only write inside the project folder and cannot start programs or use the network.",
        {"project_id": pid_schema, "script": {"type": "string", "description": "Blender Python source for this step only"},
         "step": {"type": "string", "description": "Short title shown to the user, max 80 chars, e.g. 'Beak'"},
         "new_build": {"type": "boolean", "description": "true on the FIRST step of a new design: clears the previous build timeline"},
         "frame": {"type": "boolean", "description": "Keep the whole model in view after the step (default true)"},
         "snapshot": {"type": "boolean", "description": "Save a timeline snapshot after the step (default true)"},
         "timeout_s": {"type": "integer", "description": "5-600, default 120"}},
        ["project_id", "script"],
    )
    def live_run_script(args):
        pdir = workspace.project_dir(args.get("project_id"))
        script = args.get("script")
        if not isinstance(script, str) or not script.strip():
            raise ToolError("script (Blender Python) is required.")
        if len(script.encode("utf-8")) > MAX_SCRIPT_BYTES:
            raise ToolError(f"script is larger than {MAX_SCRIPT_BYTES} bytes; split it into stages.")
        timeout = bounded_int(args.get("timeout_s"), 120, 5, 600, "timeout_s")
        step = args.get("step")
        if step is not None and not isinstance(step, str):
            raise ToolError("step must be a short text title.")
        runs = pdir / "_runs"
        runs.mkdir(exist_ok=True)
        log = runs / f"live-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.py"
        log.write_text(script, encoding="utf-8")  # audit trail of what ran in the live session
        payload = {"code": script, "allowed_dirs": [str(pdir)], "step": (step or "").strip()[:80],
                   "new_build": bool(args.get("new_build")), "frame": args.get("frame", True) is not False,
                   "snapshot": args.get("snapshot", True) is not False}
        result = bridge_call("execute_code", payload, timeout=timeout)
        out = {"ok": result.get("executed", False), "script_log": workspace.rel(log), **result}
        if not out["ok"]:
            out["error"] = result.get("error", "The script failed.")
        return out

    VIEWS = ["current", "front", "back", "left", "right", "top", "bottom", "iso", "iso_back", "camera"]
    SHADINGS = ["WIREFRAME", "SOLID", "MATERIAL", "RENDERED"]

    def capture(project_id, views, shading, prefix, max_width):
        pdir = workspace.project_dir(project_id)
        previews = pdir / "previews"
        previews.mkdir(exist_ok=True)
        if shading is not None and shading not in SHADINGS:
            raise ToolError(f"shading must be one of {SHADINGS}.")
        bad = [v for v in views if v not in VIEWS]
        if bad:
            raise ToolError(f"unknown view {bad}; use any of {VIEWS}.")
        width = bounded_int(max_width, 800, 160, 2000, "max_width")
        res = bridge_call("capture", {"views": views, "dir": str(previews), "prefix": prefix, "max_width": width,
                                      "shading": shading}, timeout=90)
        shots, files = [], []
        for shot in res.get("shots", []):
            path = Path(shot.get("path", "")) if shot.get("path") else None
            if path is not None and path.is_file() and path.stat().st_size > 0 and previews in path.parents:
                shots.append({"view": shot["view"], "preview": workspace.rel(path)})
                files.append(str(path))
            else:
                shots.append({"view": shot.get("view"), "error": shot.get("error", "no image was written")})
        return {"ok": bool(files), "shots": shots, "shading": res.get("shading"), "_images": files}

    @server.tool(
        "live_screenshot",
        "Look at the live 3D viewport. The image is returned to you (if your model can see images) and saved in the project's previews folder. "
        "`view` picks the angle without disturbing the user's own view: current, front, back, left, right, top, bottom, iso, iso_back, camera. "
        "Use shading MATERIAL to see the colours you assigned. If you cannot see images, use live_inspect for numbers instead.",
        {"project_id": pid_schema, "view": {"type": "string", "enum": VIEWS, "description": "default current"},
         "shading": {"type": "string", "enum": SHADINGS, "description": "Temporarily override viewport shading, e.g. MATERIAL"},
         "output_name": {"type": "string", "description": "PNG name (kept for old calls); default live-<view>.png"},
         "max_width": {"type": "integer", "description": "160-2000, default 800"}},
        ["project_id"],
    )
    def live_screenshot(args):
        view = args.get("view") or "current"
        name = args.get("output_name")
        if name and not png_name_re.match(name):
            raise ToolError("output_name must be a plain name ending in .png.")
        prefix = name[:-4] if name else "live"
        return capture(args.get("project_id"), [view], args.get("shading"), prefix, args.get("max_width"))

    @server.tool(
        "live_views",
        "Capture several angles at once (default front, right, top, iso) to check proportions, symmetry and colours. Costs one tool call; "
        "all images are returned to you and saved in previews/. Use it after the main shapes exist and again before finishing.",
        {"project_id": pid_schema,
         "views": {"type": "array", "items": {"type": "string", "enum": VIEWS}, "description": "1-6 angles"},
         "shading": {"type": "string", "enum": SHADINGS}, "max_width": {"type": "integer", "description": "160-2000, default 640"}},
        ["project_id"],
    )
    def live_views(args):
        views = args.get("views") or ["front", "right", "top", "iso"]
        if not isinstance(views, list) or not 1 <= len(views) <= 6:
            raise ToolError("views must be a list of 1-6 angles.")
        return capture(args.get("project_id"), [str(v) for v in views], args.get("shading"), "views", args.get("max_width") or 640)

    @server.tool(
        "live_inspect",
        "Numbers, not pictures: every part's size and position, overall size, FLOATING parts that touch nothing, left/right pairs that are not "
        "mirrored, parts outside the camera frame, and colours. Works for any model; use it to verify proportions and that body parts are attached.",
        {},
    )
    def live_inspect(_args):
        return {"ok": True, "inspect": bridge_call("inspect", {}, timeout=60)}

    # ---- animation: rig a human, apply a motion preset, scrub, preview ----------------------------------------------

    OBJ_NAME = re.compile(r"^[^\x00-\x1f]{1,120}$")
    PRESETS = ["walk", "idle", "wave"]

    @server.tool(
        "live_rig_human",
        "Rig a humanoid mesh in the live scene: fits Rigify's human metarig to the mesh, generates the control rig (object 'rig') and binds the "
        "mesh with automatic weights, then tests that moving a hand control really deforms the mesh. The body must be ONE mesh with modifiers "
        "applied, standing on z=0 facing -Y, built to the joint positions from live_metarig_joints (see the blender-human skill). Read `warnings` in the result.",
        {"body": {"type": "string", "description": "Name of the body mesh object"}}, ["body"],
    )
    def live_rig_human(args):
        body = args.get("body")
        if not isinstance(body, str) or not OBJ_NAME.match(body):
            raise ToolError("body must be the name of a mesh object.")
        return {"ok": True, "rig": bridge_call("rig_human", {"body": body}, timeout=180)}

    @server.tool(
        "live_metarig_joints",
        "Where Rigify's human rig expects the joints (hips, spine, neck, head, shoulder, elbow, wrist, hip, knee, ankle, toe) for a person of a given "
        "height: feet at z=0, facing -Y, centred on x=0, left side listed (mirror x for the right). Call this BEFORE building a human you want to "
        "rig, and place the vertices of your Skin-modifier skeleton at these points; then live_rig_human lines up and the weights work. Creates nothing.",
        {"height": {"type": "number", "description": "metres, default 1.75"}},
    )
    def live_metarig_joints(args):
        height = args.get("height", 1.75)
        if isinstance(height, bool) or not isinstance(height, (int, float)) or not 0.3 <= height <= 10:
            raise ToolError("height must be a number of metres from 0.3 to 10.")
        return {"ok": True, **bridge_call("metarig_joints", {"height": height}, timeout=60)}

    @server.tool(
        "live_animate",
        "Apply a motion preset to a Rigify rig made by live_rig_human: 'walk' (24-frame in-place walk cycle, loops), 'idle' (96-frame breathing, loops), "
        "'wave' (right hand waves once). It keys the control bones, sets the frame range and replaces earlier animation on the rig. "
        "Judge the result with live_filmstrip, then refine with your own keyframes in live_run_script.",
        {"preset": {"type": "string", "enum": PRESETS}, "rig": {"type": "string", "description": "Rig object name, default 'rig'"},
         "frames": {"type": "integer", "description": "Loop length 8-240 (default 24 walk, 96 idle, 48 wave)"},
         "strength": {"type": "number", "description": "Motion size 0.2-3, default 1"},
         "forward": {"type": "string", "enum": ["-Y", "+Y"], "description": "Direction the character faces, default -Y"}},
        ["preset"],
    )
    def live_animate(args):
        preset = args.get("preset")
        if preset not in PRESETS:
            raise ToolError(f"preset must be one of {PRESETS}.")
        rig = args.get("rig") or "rig"
        if not isinstance(rig, str) or not OBJ_NAME.match(rig):
            raise ToolError("rig must be an object name.")
        frames = bounded_int(args.get("frames"), None, 8, 240, "frames")
        strength = args.get("strength")
        if strength is not None and (isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0.2 <= strength <= 3):
            raise ToolError("strength must be a number from 0.2 to 3.")
        if args.get("forward") not in (None, "-Y", "+Y"):
            raise ToolError("forward must be '-Y' or '+Y'.")
        payload = {"preset": preset, "rig": rig, "frames": frames, "strength": strength, "forward": args.get("forward") or "-Y"}
        return {"ok": True, "animation": bridge_call("animate", payload, timeout=120)}

    @server.tool("live_animation_info",
                 "Frame range, fps, current frame, whether the timeline is playing, and every animated object (key count, first/last key, looping).", {})
    def live_animation_info(_args):
        return {"ok": True, "animation": bridge_call("animation_info", {}, timeout=30)}

    @server.tool("live_set_frame", "Move the timeline to a frame so you (and the user) see the pose at that frame.",
                 {"frame": {"type": "integer", "description": "0-100000"}}, ["frame"])
    def live_set_frame(args):
        frame = bounded_int(args.get("frame"), None, 0, 100000, "frame")
        if frame is None:
            raise ToolError("frame is required.")
        return {"ok": True, **bridge_call("set_frame", {"frame": frame}, timeout=30)}

    @server.tool("live_play", "Start, stop or toggle timeline playback in the user's Blender window so they can watch the animation.",
                 {"action": {"type": "string", "enum": ["start", "stop", "toggle"]}})
    def live_play(args):
        action = args.get("action") or "toggle"
        if action not in ("start", "stop", "toggle"):
            raise ToolError("action must be start, stop or toggle.")
        return {"ok": True, **bridge_call("play", {"action": action}, timeout=30)}

    @server.tool(
        "live_filmstrip",
        "Stills of one view at several frames (1-8) to check how the motion looks, e.g. frames 1, 7, 13, 19 of a walk cycle. Images are returned to you "
        "and saved in previews/. The timeline is put back afterwards.",
        {"project_id": pid_schema, "frames": {"type": "array", "items": {"type": "integer"}, "description": "1-8 frame numbers"},
         "view": {"type": "string", "enum": VIEWS, "description": "default iso"}, "max_width": {"type": "integer", "description": "160-2000, default 480"}},
        ["project_id", "frames"],
    )
    def live_filmstrip(args):
        pdir = workspace.project_dir(args.get("project_id"))
        frames = args.get("frames")
        if (not isinstance(frames, list) or not 1 <= len(frames) <= 8
                or any(isinstance(f, bool) or not isinstance(f, int) or not 0 <= f <= 100000 for f in frames)):
            raise ToolError("frames must be a list of 1-8 whole frame numbers.")
        view = args.get("view") or "iso"
        if view not in VIEWS:
            raise ToolError(f"unknown view; use any of {VIEWS}.")
        previews = pdir / "previews"
        previews.mkdir(exist_ok=True)
        width = bounded_int(args.get("max_width"), 480, 160, 2000, "max_width")
        res = bridge_call("filmstrip", {"frames": frames, "view": view, "dir": str(previews), "prefix": "film", "max_width": width}, timeout=120)
        shots, files = [], []
        for shot in res.get("shots", []):
            path = Path(shot.get("path", "")) if shot.get("path") else None
            if path is not None and path.is_file() and path.stat().st_size > 0 and previews in path.parents:
                shots.append({"frame": shot["frame"], "preview": workspace.rel(path)})
                files.append(str(path))
            else:
                shots.append({"frame": shot.get("frame"), "error": shot.get("error", "no image was written")})
        return {"ok": bool(files), "shots": shots, "_images": files}

    @server.tool(
        "live_playblast",
        "Render a quick preview VIDEO (MP4) of the animation from the viewport into the project's previews folder. The user can play it in the RuXt "
        "Blender panel. Typically 10-40 seconds for a 24-96 frame loop. Prefer this over a full render to show motion.",
        {"project_id": pid_schema, "output_name": {"type": "string", "description": "MP4 name, default animation.mp4"},
         "start": {"type": "integer"}, "end": {"type": "integer"},
         "width": {"type": "integer", "description": "160-1920, default 960"},
         "view": {"type": "string", "enum": VIEWS, "description": "default iso (camera needs an active camera)"},
         "timeout_s": {"type": "integer", "description": "10-900, default 300"}},
        ["project_id"],
    )
    def live_playblast(args):
        pdir = workspace.project_dir(args.get("project_id"))
        name = args.get("output_name") or "animation.mp4"
        if not MP4_NAME.match(name):
            raise ToolError("output_name must be a plain name ending in .mp4.")
        view = args.get("view") or "iso"
        if view not in VIEWS:
            raise ToolError(f"unknown view; use any of {VIEWS}.")
        timeout = bounded_int(args.get("timeout_s"), 300, 10, 900, "timeout_s")
        payload = {"view": view, "width": bounded_int(args.get("width"), 960, 160, 1920, "width"),
                   "start": bounded_int(args.get("start"), None, 0, 100000, "start"), "end": bounded_int(args.get("end"), None, 0, 100000, "end")}
        previews = pdir / "previews"
        previews.mkdir(exist_ok=True)
        out = previews / name
        res = bridge_call("playblast", {**payload, "path": str(out)}, timeout=timeout)
        if not out.is_file() or out.stat().st_size == 0:
            raise ToolError("Blender finished but no video was written.")
        ui_dir = bridge_file().parent / "blender-ui"  # the RuXt panel plays the newest preview from here
        ui_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out, ui_dir / "playblast.mp4")
        return {"ok": True, "video": workspace.rel(out), "frames": res.get("frames"), "fps": res.get("fps"), "size": res.get("size"),
                "bytes": out.stat().st_size, "note": "The user can play it in the RuXt Blender panel (Animation card)."}

    TASK_TYPES = ["object", "character", "animal", "interior", "environment", "animation", "other"]
    STYLES = ["realistic", "stylized", "low-poly", "cartoon", "toon", "other"]

    # ---- the generic pipeline's last two stages: review gate and delivery ----------------------------------------

    NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,80}$")
    IMPORT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,100}\.(glb|gltf|fbx|obj)$", re.I)
    EXPORT_FORMATS = ["glb", "fbx", "obj"]
    ENGINES = ["CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"]

    def check_kind(args):
        kind = args.get("type") or "other"
        if kind not in TASK_TYPES:
            raise ToolError(f"type must be one of {TASK_TYPES}.")
        return kind

    @server.tool(
        "live_review",
        "Quality gate for ANY kind of model or scene. Runs checks and returns pass/warn/fail/info with a hint for each: scale for this kind of subject, "
        "parts that float or are not connected, things not resting on the ground, missing materials, default names, no light, no camera or a camera that "
        "does not frame the work, triangle budget, empty meshes, left/right symmetry (character/animal), animation present. Run it after the main "
        "build, again after materials and lighting, and before delivering; fix every `fail` and sensible `warn`.",
        {"type": {"type": "string", "enum": TASK_TYPES, "description": "kind of task, default other"},
         "budget_tris": {"type": "integer", "description": "triangle budget override"},
         "expected_size": {"type": "array", "items": {"type": "number"}, "description": "[min, max] metres for the largest dimension"}},
    )
    def live_review(args):
        payload = {"type": check_kind(args)}
        if args.get("budget_tris") is not None:
            payload["budget_tris"] = bounded_int(args.get("budget_tris"), None, 1000, 100_000_000, "budget_tris")
        size = args.get("expected_size")
        if size is not None:
            if (not isinstance(size, list) or len(size) != 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in size)
                    or not 0 < size[0] < size[1]):
                raise ToolError("expected_size must be [min, max] in metres with 0 < min < max.")
            payload["expected_size"] = size
        return {"ok": True, "review": bridge_call("review", payload, timeout=90), "_soft": True}

    @server.tool(
        "live_export",
        "Export the live scene (or only the selected objects) to glb, fbx or obj in the project's exports/ folder, e.g. for a game engine or 3D print.",
        {"project_id": pid_schema, "format": {"type": "string", "enum": EXPORT_FORMATS},
         "name": {"type": "string", "description": "file name without extension, default model"},
         "selected_only": {"type": "boolean"}},
        ["project_id", "format"],
    )
    def live_export(args):
        pdir = workspace.project_dir(args.get("project_id"))
        fmt = args.get("format")
        name = args.get("name") or "model"
        if fmt not in EXPORT_FORMATS:
            raise ToolError(f"format must be one of {EXPORT_FORMATS}.")
        if not NAME_RE.match(name):
            raise ToolError("name must be a plain file name without extension.")
        out = pdir / "exports" / f"{name}.{fmt}"
        out.parent.mkdir(exist_ok=True)
        bridge_call("export", {"path": str(out), "selected_only": bool(args.get("selected_only"))}, timeout=300)
        if not out.is_file() or out.stat().st_size == 0:
            raise ToolError("Blender reported success but the export file was not written.")
        return {"ok": True, "file": workspace.rel(out), "bytes": out.stat().st_size}

    @server.tool(
        "live_import",
        "Import a model file the user put in the project folder (glb, gltf, fbx or obj) into the live scene. Returns the names of the new objects.",
        {"project_id": pid_schema, "file": {"type": "string", "description": "plain file name inside the project, e.g. chair.glb"}},
        ["project_id", "file"],
    )
    def live_import(args):
        pdir = workspace.project_dir(args.get("project_id"))
        name = args.get("file")
        if not isinstance(name, str) or not IMPORT_RE.match(name):
            raise ToolError("file must be a plain name of a .glb, .gltf, .fbx or .obj file in the project.")
        path = pdir / name
        if not path.is_file():
            raise ToolError(f"{name} was not found in the project folder.")
        before = {o["name"] for o in bridge_call("scene_info", {"max_objects": 1000}, timeout=60).get("objects", [])}
        bridge_call("import", {"path": str(path)}, timeout=300)
        after = bridge_call("scene_info", {"max_objects": 1000}, timeout=60).get("objects", [])
        return {"ok": True, "imported": name, "new_objects": [o["name"] for o in after if o["name"] not in before][:60]}

    def write_summary(pdir, name, kind, review, steps, files, warnings):
        plan_file = pdir / PLAN_NAME
        plan = json.loads(plan_file.read_text(encoding="utf-8")) if plan_file.is_file() else None
        lines = [f"# {name}", "", f"Kind: {kind}  |  Made with Omer Balika in live Blender", ""]
        if plan:
            lines += ["## Brief", f"- Goal: {plan.get('goal') or '-'}"]
            for key in ("style", "scale"):
                if plan.get(key):
                    lines.append(f"- {key.title()}: {plan[key]}")
            if plan.get("assumptions"):
                lines += ["- Assumptions:"] + [f"  - {x}" for x in plan["assumptions"]]
            prog = plan_progress(plan)
            lines += ["", f"## Plan ({prog['done']}/{prog['total']} steps done)"]
            for ph in plan.get("phases", []):
                lines.append(f"- {ph['name']}: " + ", ".join(f"{st['title']} [{st['status']}]" for st in ph["steps"]))
            if plan.get("steps"):
                lines.append("- " + ", ".join(f"{st['title']} [{st['status']}]" for st in plan["steps"]))
        stats = review.get("stats", {})
        lines += ["", "## Model", f"- Objects: {stats.get('objects')}", f"- Triangles: {stats.get('triangles'):,}" if isinstance(stats.get("triangles"), int) else "- Triangles: ?",
                  f"- Size (m): {stats.get('size')}", f"- Lights: {stats.get('lights')}, camera: {stats.get('camera')}"]
        lines += ["", f"## Review ({'passed' if review.get('passed') else 'has failures'}: {review.get('counts')})"]
        for c in review.get("checks", []):
            lines.append(f"- [{c['status']}] {c['id']}: {c['message']}")
        if steps:
            lines += ["", "## Build steps"] + [f"{st['n']}. {st['title']}" + ("" if st.get("ok") else " (failed)") for st in steps]
        lines += ["", "## Files"] + [f"- {f['file']} ({f['bytes']:,} bytes)" for f in files]
        if warnings:
            lines += ["", "## Notes"] + [f"- {w}" for w in warnings]
        out = pdir / "SUMMARY.md"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out

    @server.tool(
        "live_deliver",
        "Final stage for any job: saves the .blend, runs the review, makes a final image (a render if the scene has a camera, otherwise a viewport shot), "
        "optionally a turntable video of the model, exports glb/fbx/obj, and writes SUMMARY.md (brief, plan progress, stats, review, files) in the project. "
        "Run live_review and fix problems first. Report the returned file list to the user.",
        {"project_id": pid_schema, "name": {"type": "string", "description": "base file name, default model"},
         "type": {"type": "string", "enum": TASK_TYPES}, "final_render": {"type": "boolean", "description": "default true"},
         "engine": {"type": "string", "enum": ENGINES, "description": "override the render engine for the final image"},
         "turntable": {"type": "boolean", "description": "also make an orbit video (default false)"},
         "turntable_frames": {"type": "integer", "description": "24-360, default 96"},
         "exports": {"type": "array", "items": {"type": "string", "enum": EXPORT_FORMATS}, "description": "default [\"glb\"], [] for none"},
         "timeout_s": {"type": "integer", "description": "30-1800, default 600"}},
        ["project_id"],
    )
    def live_deliver(args):
        pdir = workspace.project_dir(args.get("project_id"))
        name = args.get("name") or "model"
        if not NAME_RE.match(name):
            raise ToolError("name must be a plain file name without extension.")
        kind = check_kind(args)
        formats = args.get("exports", ["glb"])
        if not isinstance(formats, list) or any(f not in EXPORT_FORMATS for f in formats):
            raise ToolError(f"exports must be a list of {EXPORT_FORMATS}.")
        engine = args.get("engine")
        if engine is not None and engine not in ENGINES:
            raise ToolError(f"engine must be one of {ENGINES}.")
        timeout = bounded_int(args.get("timeout_s"), 600, 30, 1800, "timeout_s")
        frames = bounded_int(args.get("turntable_frames"), 96, 24, 360, "turntable_frames")
        files, warnings, images = [], [], []

        def record(path, label):
            if path.is_file() and path.stat().st_size > 0:
                files.append({"file": workspace.rel(path), "bytes": path.stat().st_size, "kind": label})
                return True
            return False

        blend = blend_file(args.get("project_id"), f"{name}.blend", must_exist=False)
        bridge_call("save", {"path": str(blend)}, timeout=120)
        if not record(blend, "blend"):
            raise ToolError("Blender reported success but the .blend was not written.")

        review = bridge_call("review", {"type": kind}, timeout=90)
        previews = pdir / "previews"
        previews.mkdir(exist_ok=True)

        if args.get("final_render", True) is not False:
            final = previews / f"{name}-final.png"
            try:
                if review["stats"].get("camera"):
                    payload = {"path": str(final)}
                    if engine:
                        payload["engine"] = engine
                    bridge_call("render", payload, timeout=timeout)
                else:
                    shot = bridge_call("capture", {"views": ["iso"], "dir": str(previews), "prefix": f"{name}-final", "max_width": 1280,
                                                   "shading": "MATERIAL"}, timeout=90)["shots"][0]
                    Path(shot["path"]).replace(final)
                    warnings.append("The scene has no camera, so the final image is a viewport shot; add a camera for a real render.")
                if record(final, "final image"):
                    images.append(str(final))
            except ToolError as exc:
                warnings.append(f"Final image failed: {exc}")

        if args.get("turntable"):
            video = previews / f"{name}-turntable.mp4"
            try:
                bridge_call("turntable", {"path": str(video), "frames": frames, "width": 960}, timeout=timeout)
                if record(video, "turntable video"):
                    ui_dir = bridge_file().parent / "blender-ui"
                    ui_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(video, ui_dir / "playblast.mp4")
            except ToolError as exc:
                warnings.append(f"Turntable failed: {exc}")

        for fmt in formats:
            out = pdir / "exports" / f"{name}.{fmt}"
            out.parent.mkdir(exist_ok=True)
            try:
                bridge_call("export", {"path": str(out), "selected_only": False}, timeout=300)
                record(out, f"{fmt} export")
            except ToolError as exc:
                warnings.append(f"{fmt} export failed: {exc}")

        try:
            steps = bridge_call("steps", {}, timeout=10).get("steps", [])
        except ToolError:
            steps = []
        if not review.get("passed"):
            warnings.append("The review still has failures; fix them and deliver again.")
        summary = write_summary(pdir, name, kind, review, steps, files, warnings)
        record(summary, "summary")
        issues = [{"status": c["status"], "id": c["id"], "message": c["message"]} for c in review.get("checks", []) if c["status"] in ("fail", "warn")]
        return {"ok": True, "files": files, "review": {"passed": review.get("passed"), "counts": review.get("counts"), "issues": issues},
                "warnings": warnings, "summary": workspace.rel(summary), "_images": images}

    # ---- environment toolkit ----------------------------------------------------------------------------------------

    PALETTES = ["grass", "island", "desert", "snow", "rock"]
    LIGHT_PRESETS = ["studio", "outdoor_day", "golden_hour", "night", "interior"]
    SHOTS = ["hero", "front", "side", "back", "top", "wide", "closeup"]

    def obj_names(value, label, required=True, limit=50):
        if value is None:
            if required:
                raise ToolError(f"{label} is required.")
            return []
        if (not isinstance(value, list) or len(value) > limit or (required and not value)
                or any(not isinstance(v, str) or not OBJ_NAME.match(v) for v in value)):
            raise ToolError(f"{label} must be a list of 1-{limit} object names.")
        return value

    def number(args, key, lo, hi, kind=float):
        value = args.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            raise ToolError(f"{key} must be a number from {lo} to {hi}.")
        if kind is int and value != int(value):
            raise ToolError(f"{key} must be a whole number.")
        return kind(value)

    @server.tool(
        "live_terrain",
        "Create ground for an environment: a displaced grid with fractal hills (named Terrain, in collection Ground) with a height-based color material. "
        "`flat_radius` flattens the middle for buildings, `island` fades the edges below sea level, `water_level` adds a water plane. Replaces an object "
        "with the same name. Use it first for any outdoor scene, then place things on it with live_scatter / live_snap_to_ground.",
        {"size": {"type": "number", "description": "side length in metres, 5-5000, default 100"},
         "resolution": {"type": "integer", "description": "grid segments per side 8-256, default 96"},
         "height": {"type": "number", "description": "hill height in metres, default 6% of size"},
         "noise_scale": {"type": "number", "description": "feature size in metres (larger = broader hills)"},
         "seed": {"type": "integer"}, "flat_radius": {"type": "number", "description": "flat area in the middle, metres"},
         "flat_height": {"type": "number", "description": "height of that flat area (default 30% of height, above the water)"},
         "island": {"type": "boolean"}, "palette": {"type": "string", "enum": PALETTES},
         "water_level": {"type": "number", "description": "z of a water plane; omit for none"},
         "name": {"type": "string", "description": "default Terrain"}},
    )
    def live_terrain(args):
        payload = {"size": number(args, "size", 5, 5000), "resolution": number(args, "resolution", 8, 256, int),
                   "height": number(args, "height", 0, 5000), "noise_scale": number(args, "noise_scale", 1, 20000),
                   "seed": number(args, "seed", 0, 100000, int), "flat_radius": number(args, "flat_radius", 0, 5000),
                   "flat_height": number(args, "flat_height", -5000, 5000),
                   "island": bool(args.get("island")), "water_level": number(args, "water_level", -5000, 5000)}
        if args.get("palette") is not None:
            if args["palette"] not in PALETTES:
                raise ToolError(f"palette must be one of {PALETTES}.")
            payload["palette"] = args["palette"]
        if args.get("name") is not None:
            if not isinstance(args["name"], str) or not OBJ_NAME.match(args["name"]):
                raise ToolError("name must be an object name.")
            payload["name"] = args["name"]
        return {"ok": True, "terrain": bridge_call("terrain", payload, timeout=120)}

    @server.tool(
        "live_scatter",
        "Place many linked copies of one or more objects on a surface (trees, rocks, grass tufts, lamp posts, houses, crowds). The sources are copied with "
        "SHARED mesh data, so hundreds of copies are cheap; they can have child parts. Each copy sits on the surface with random rotation and size, and "
        "obeys `max_slope_deg`, `min_distance` (spacing), `min_height`/`max_height`, `avoid` (keep-out around other objects such as a house) and `area` "
        "([cx, cy, radius] to limit placement to a disc). Build the source once with live_run_script first (place it anywhere; use hide_source to hide it).",
        {"sources": {"type": "array", "items": {"type": "string"}, "description": "1-50 object names; each copy picks one at random"},
         "target": {"type": "string", "description": "surface object, default Terrain"}, "count": {"type": "integer", "description": "1-3000, default 50"},
         "seed": {"type": "integer"}, "min_scale": {"type": "number"}, "max_scale": {"type": "number"},
         "max_slope_deg": {"type": "number", "description": "0-90, default 35 (skip steeper ground)"},
         "min_distance": {"type": "number", "description": "minimum spacing between copies, metres"},
         "align_to_normal": {"type": "number", "description": "0 = upright, 1 = follow the slope"},
         "sink": {"type": "number", "description": "0-0.5, fraction of the height pushed into the ground (rocks)"},
         "min_height": {"type": "number", "description": "only above this world z"}, "max_height": {"type": "number", "description": "only below this world z"},
         "avoid": {"type": "array", "items": {"type": "string"}, "description": "objects to keep clear of"},
         "avoid_margin": {"type": "number", "description": "extra clearance around avoided objects, metres (default 1)"},
         "area": {"type": "array", "items": {"type": "number"}, "description": "[cx, cy, radius]"},
         "random_rotation": {"type": "boolean", "description": "random turn around the vertical axis (default true)"},
         "collection": {"type": "string"}, "hide_source": {"type": "boolean"}},
        ["sources"],
    )
    def live_scatter(args):
        payload = {"sources": obj_names(args.get("sources"), "sources"), "count": number(args, "count", 1, 3000, int),
                   "seed": number(args, "seed", 0, 1_000_000, int), "min_scale": number(args, "min_scale", 0.05, 50),
                   "max_scale": number(args, "max_scale", 0.05, 50), "max_slope_deg": number(args, "max_slope_deg", 0, 90),
                   "min_distance": number(args, "min_distance", 0, 500), "align_to_normal": number(args, "align_to_normal", 0, 1),
                   "sink": number(args, "sink", 0, 0.5), "min_height": number(args, "min_height", -100000, 100000),
                   "max_height": number(args, "max_height", -100000, 100000), "avoid": obj_names(args.get("avoid"), "avoid", required=False),
                   "avoid_margin": number(args, "avoid_margin", 0, 100), "random_rotation": args.get("random_rotation", True) is not False,
                   "hide_source": bool(args.get("hide_source"))}
        if args.get("target") is not None:
            payload["target"] = obj_names([args["target"]], "target")[0]
        area = args.get("area")
        if area is not None:
            if (not isinstance(area, list) or len(area) != 3 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in area)
                    or not 0 < area[2] <= 100000):
                raise ToolError("area must be [cx, cy, radius] with a positive radius.")
            payload["area"] = area
        if args.get("collection") is not None:
            if not isinstance(args["collection"], str) or not OBJ_NAME.match(args["collection"]):
                raise ToolError("collection must be a name.")
            payload["collection"] = args["collection"]
        return {"ok": True, "scatter": bridge_call("scatter", {k: v for k, v in payload.items() if v is not None}, timeout=180)}

    @server.tool(
        "live_snap_to_ground",
        "Drop objects straight down so their lowest point rests on a surface (the target, e.g. Terrain) or on z = 0 if no target is given. Use it for houses, "
        "props and anything placed by hand in an outdoor scene so nothing floats or sinks.",
        {"objects": {"type": "array", "items": {"type": "string"}}, "target": {"type": "string", "description": "surface object; omit for the z = 0 plane"},
         "offset": {"type": "number", "description": "extra height above the surface, metres"}},
        ["objects"],
    )
    def live_snap_to_ground(args):
        payload = {"objects": obj_names(args.get("objects"), "objects"), "offset": number(args, "offset", -100, 100)}
        if args.get("target") is not None:
            payload["target"] = obj_names([args["target"]], "target")[0]
        return {"ok": True, "result": bridge_call("snap_to_ground", {k: v for k, v in payload.items() if v is not None}, timeout=60)}

    @server.tool(
        "live_lighting",
        "One-call lighting and world for a look: studio (3-point on a dark backdrop), outdoor_day (sun + sky), golden_hour (low warm sun + sky), night (moonlight), "
        "interior (ceiling panel + soft fills, uses the room's bounds). Sizes and distances adapt to the scene. Replaces earlier RuXt lights; your own lights stay.",
        {"preset": {"type": "string", "enum": LIGHT_PRESETS}, "strength": {"type": "number", "description": "0.1-5, default 1"}},
        ["preset"],
    )
    def live_lighting(args):
        if args.get("preset") not in LIGHT_PRESETS:
            raise ToolError(f"preset must be one of {LIGHT_PRESETS}.")
        payload = {"preset": args["preset"], "strength": number(args, "strength", 0.1, 5)}
        return {"ok": True, "lighting": bridge_call("lighting", {k: v for k, v in payload.items() if v is not None}, timeout=60)}

    @server.tool(
        "live_camera_frame",
        "Place or move the scene camera so the subjects (default: everything) fill the frame, and make it the active camera. shot: hero (3/4 view), front, side, "
        "back, top, wide, closeup. Optional thirds composition, depth of field and focal length. Do this before the final render or live_deliver.",
        {"subjects": {"type": "array", "items": {"type": "string"}, "description": "object or collection names to frame (e.g. [\"House_Walls\", \"Trees\"]); omit for the whole scene"},
         "shot": {"type": "string", "enum": SHOTS}, "focal_length": {"type": "number", "description": "mm, 10-300, default 40"},
         "margin": {"type": "number", "description": "1-3, default 1.15 (space around the subject)"},
         "thirds": {"type": "boolean"}, "depth_of_field": {"type": "boolean"}, "reuse": {"type": "boolean", "description": "move the existing camera (default true)"}},
    )
    def live_camera_frame(args):
        shot = args.get("shot") or "hero"
        if shot not in SHOTS:
            raise ToolError(f"shot must be one of {SHOTS}.")
        payload = {"shot": shot, "subjects": obj_names(args.get("subjects"), "subjects", required=False), "focal_length": number(args, "focal_length", 10, 300),
                   "margin": number(args, "margin", 1, 3), "thirds": bool(args.get("thirds")), "depth_of_field": bool(args.get("depth_of_field")),
                   "reuse": args.get("reuse", True) is not False}
        return {"ok": True, "camera": bridge_call("camera_frame", {k: v for k, v in payload.items() if v is not None}, timeout=60)}

    # ---- keeping a long job on track: a plan the agent writes down, and what the add-on has already built ----

    PLAN_NAME = "plan.json"
    MAX_PLAN_BYTES = 30_000

    def _step(st):
        title = st.get("title", "") if isinstance(st, dict) else st
        status = st.get("status") if isinstance(st, dict) else None
        return {"title": str(title)[:120], "status": status if status in ("todo", "doing", "done") else "todo"}

    def clean_plan(plan):
        """Validate and bound a plan object. Accepts flat `steps` or grouped `phases`."""
        if not isinstance(plan, dict):
            raise ToolError("plan must be an object like {goal, type, style, phases: [{name, steps: [{title, status}]}], ...}.")
        out = {"goal": str(plan.get("goal", ""))[:500], "notes": str(plan.get("notes", ""))[:2000]}
        if plan.get("type") is not None:
            if plan["type"] not in TASK_TYPES:
                raise ToolError(f"plan.type must be one of {TASK_TYPES}.")
            out["type"] = plan["type"]
        if plan.get("style") is not None:
            out["style"] = str(plan["style"])[:40]
        for key, limit in (("scale", 200), ("deliverables", 120), ("subjects", 120), ("assumptions", 300), ("acceptance", 200)):
            val = plan.get(key)
            if val is None:
                continue
            if key == "scale":
                out[key] = str(val)[:limit]
            else:
                if not isinstance(val, list) or len(val) > 30:
                    raise ToolError(f"plan.{key} must be a list of at most 30 short texts.")
                out[key] = [str(v)[:limit] for v in val]
        phases, steps = plan.get("phases"), plan.get("steps", [])
        total = 0
        if phases is not None:
            if not isinstance(phases, list) or len(phases) > 12:
                raise ToolError("plan.phases must be a list of at most 12 phases.")
            out["phases"] = []
            for ph in phases:
                if not isinstance(ph, dict):
                    raise ToolError("each phase must be {name, steps: [...]}.")
                raw_steps = ph.get("steps") or []
                if not isinstance(raw_steps, list) or len(raw_steps) > 30:
                    raise ToolError("each phase may have at most 30 steps.")
                sts = [_step(x) for x in raw_steps]
                total += len(sts)
                out["phases"].append({"name": str(ph.get("name", ""))[:80], "steps": sts})
        else:
            if not isinstance(steps, list) or len(steps) > 80:
                raise ToolError("plan.steps must be a list of at most 80 steps.")
            out["steps"] = [_step(x) for x in steps]
            total = len(out["steps"])
        if total > 80:
            raise ToolError("a plan may have at most 80 steps in total.")
        return out

    def plan_progress(plan):
        steps = [st for ph in plan.get("phases", []) for st in ph["steps"]] + plan.get("steps", [])
        return {"done": sum(1 for st in steps if st["status"] == "done"), "total": len(steps)}

    @server.tool(
        "build_plan",
        "Write down (or read back) the plan for the current job so a long task survives interruptions and 'continue'. Call it once after you have "
        "classified the task: {goal, type (object|character|animal|interior|environment|animation|other), style, scale, subjects: [...], "
        "assumptions: [...], phases: [{name, steps: [{title, status: todo|doing|done}]}], acceptance: [...], deliverables: [...], notes}. "
        "Update statuses every few steps. Call with no plan to read it.",
        {"project_id": pid_schema, "plan": {"type": "object", "description": "see tool description; flat `steps` is also accepted"}},
        ["project_id"],
    )
    def build_plan(args):
        pdir = workspace.project_dir(args.get("project_id"))
        path = pdir / PLAN_NAME
        plan = args.get("plan")
        if plan is None:
            if not path.is_file():
                return {"ok": True, "plan": None, "_soft": True}
            saved = json.loads(path.read_text(encoding="utf-8"))
            return {"ok": True, "plan": saved, "progress": plan_progress(saved)}
        clean = clean_plan(plan)
        text = json.dumps(clean, indent=1)
        if len(text.encode("utf-8")) > MAX_PLAN_BYTES:
            raise ToolError("plan is too large.")
        path.write_text(text, encoding="utf-8")
        return {"ok": True, "saved": True, "plan": clean, "progress": plan_progress(clean)}

    @server.tool(
        "live_build_status",
        "Where the job stands: the saved plan, the build steps the live Blender has finished (title, what each created, ok/failed), and the step "
        "running now. Call this first when the user says 'continue' or a turn was cut off, then carry on from the first step that is not done.",
        {"project_id": pid_schema}, ["project_id"],
    )
    def live_build_status(args):
        pdir = workspace.project_dir(args.get("project_id"))
        plan_file = pdir / PLAN_NAME
        plan = json.loads(plan_file.read_text(encoding="utf-8")) if plan_file.is_file() else None
        try:
            log = bridge_call("steps", {}, timeout=10)
            steps = [{"n": st["n"], "title": st["title"], "ok": st["ok"], "created": st.get("created", [])[:8],
                      **({"error": st["error"]} if st.get("error") else {})} for st in log.get("steps", [])]
            live = {"connected": True, "steps_done": steps, "current": log.get("current")}
        except ToolError:
            live = {"connected": False, "steps_done": [], "current": None}
        return {"ok": True, "plan": plan, "live": live, "_soft": True}

    @server.tool(
        "live_render",
        "Render the live scene's active camera to a PNG in the project's previews folder (or an animation into previews/<name>/).",
        {"project_id": pid_schema, "output_name": {"type": "string", "description": "PNG name, default live-render.png"},
         "engine": {"type": "string", "enum": ["CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"]},
         "resolution_x": {"type": "integer", "description": "64-7680"}, "resolution_y": {"type": "integer", "description": "64-4320"},
         "samples": {"type": "integer", "description": "Cycles samples 1-4096"},
         "animation": {"type": "boolean", "description": "Render the whole frame range as a PNG sequence"},
         "timeout_s": {"type": "integer", "description": "10-1800, default 300"}},
        ["project_id"],
    )
    def live_render(args):
        pdir = workspace.project_dir(args.get("project_id"))
        name = args.get("output_name") or "live-render.png"
        if not png_name_re.match(name):
            raise ToolError("output_name must be a plain name ending in .png.")
        timeout = bounded_int(args.get("timeout_s"), 300, 10, 1800, "timeout_s")
        previews = pdir / "previews"
        previews.mkdir(exist_ok=True)
        cmd = {"engine": args.get("engine"),
               "resolution_x": bounded_int(args.get("resolution_x"), None, 64, 7680, "resolution_x"),
               "resolution_y": bounded_int(args.get("resolution_y"), None, 64, 4320, "resolution_y"),
               "samples": bounded_int(args.get("samples"), None, 1, 4096, "samples")}
        if args.get("animation"):
            folder = previews / name[:-4]
            folder.mkdir(exist_ok=True)
            cmd.update(animation=True, path=str(folder / "frame_"))
            res = bridge_call("render", cmd, timeout=timeout)
            return {"ok": True, "animation": True, "folder": workspace.rel(folder), "frames": res.get("frames")}
        cmd["path"] = str(previews / name)
        res = bridge_call("render", cmd, timeout=timeout)
        out = previews / name
        if not out.is_file() or out.stat().st_size == 0:
            raise ToolError("Blender finished but no render image was written.")
        return {"ok": True, "preview": workspace.rel(out), "bytes": out.stat().st_size, "resolution": res.get("resolution")}

    @server.tool("live_save", "Save the live scene as a .blend inside the project (use the same name again to overwrite).",
                 {"project_id": pid_schema, "file": {**file_schema, "description": ".blend name to save as, e.g. scene.blend"}},
                 ["project_id", "file"])
    def live_save(args):
        path = blend_file(args.get("project_id"), args.get("file"), must_exist=False)
        bridge_call("save", {"path": str(path)}, timeout=120)
        if not path.is_file() or path.stat().st_size == 0:
            raise ToolError("Blender reported success but the file was not written.")
        return {"ok": True, "saved_file": path.name, "bytes": path.stat().st_size}

    @server.tool("live_open", "Open a saved project .blend in the live Blender (unsaved changes in the current scene are lost).",
                 {"project_id": pid_schema, "file": file_schema}, ["project_id", "file"])
    def live_open(args):
        path = blend_file(args.get("project_id"), args.get("file"))
        bridge_call("open", {"path": str(path)}, timeout=120)
        return {"ok": True, "opened": path.name}
