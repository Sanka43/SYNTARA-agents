---
name: blender-design
description: Plan and build Blender scenes with generated bpy scripts, in a live visible Blender session or headless, then save, render a preview and verify the .blend
---

# Blender design

## Tools
Setup and projects
- `app_status`: is Blender installed, which version, where projects live.
- `create_project`: new project folder; returns `project_id`.
- `list_projects`: existing projects and their .blend files.

Live session (one visible Blender window)
- `live_start`: open Blender with the RuXt bridge (optionally with a project `.blend`), or reuse one already running. Call it before any other `live_*` tool.
- `live_status`: is a live session connected, which Blender version and file.
- `live_scene_info`: objects (transforms, materials, modifiers), selection, collections, render settings. Includes hand edits by the user.
- `live_object_info`: one object in detail (dimensions, mesh counts, light/camera data).
- `live_run_script`: run bpy you wrote as ONE build step in the live scene. Pass `step` (short title), `new_build: true` on the first step. Returns the objects the step `created`. The user sees it at once and can undo with Ctrl+Z.
- `live_screenshot`: look at the viewport from an angle (`view`: current, front, back, left, right, top, bottom, iso, iso_back, camera; `shading: "MATERIAL"` shows colors). The image is returned to you when your model can see images, and saved in `previews/`.
- `live_views`: several angles in one call (default front, right, top, iso). Use it to check proportions, symmetry and colors.
- `live_inspect`: the same checks as numbers (works without vision): sizes and positions of every part, `floating_parts` (not touching anything), `asymmetric_pairs`, `outside_camera`, colors.
- `live_metarig_joints`, `live_rig_human`, `live_animate` (walk / idle / wave), `live_filmstrip` (stills at several frames), `live_playblast` (MP4 preview the user plays in the RuXt panel), `live_play`, `live_set_frame`, `live_animation_info`: rigging and animation, see `blender-animation`.
- Environments: `live_terrain` (ground with hills, island, water), `live_scatter` (many linked copies on a surface with slope/spacing/keep-out rules), `live_snap_to_ground`, `live_lighting` (studio, outdoor_day, golden_hour, night, interior), `live_camera_frame` (hero, front, side, top, wide, closeup). Rules in `blender-environment`.
- `live_review`: generic quality gate (scale, floating/loose parts, ground, materials, names, light, camera, triangle budget, symmetry, animation). `live_deliver`: save + review + final image + optional turntable video + glb/fbx/obj + SUMMARY.md. `live_export` / `live_import`: single exports, or bring a user's glb/fbx/obj from the project folder into the scene.
- `build_plan`: write down / read back the plan (goal, steps with todo/doing/done) in the project.
- `live_build_status`: the saved plan plus the steps the live Blender has already finished. Call it first on "continue".
- `live_render`: render the active camera to PNG (or an animation to a frame folder) with optional engine, resolution, samples.
- `live_save`: save the live scene as a `.blend` in the project.
- `live_open`: load a saved project `.blend` into the live session.

Headless (no window)
- `run_script`: run bpy on a project. New work starts from an empty scene; pass `open_file` to continue a `.blend`; pass `save_as` to save.
- `scene_info`, `render_preview`, `validate_output`, `open_in_blender` (show a saved file to the user).

## Live workflow
1. `app_status`. Continue only if `installed` is true. If it says `store_install` (Microsoft Store Blender), headless tools cannot run on this PC: use only the `live_*` tools and `validate_output` (header check). Do not tell the user to reinstall Blender; it is installed.
2. `create_project` (or reuse the one the user names), then `live_start` (pass `file` to continue an existing `.blend`).
3. `live_scene_info` to learn what is already there. Ask nothing the scene already answers.
4. Classify the task and write the brief and phase plan as described in `blender-planning`, save it with `build_plan`, and state it in two or three lines.
5. Build as a visible sequence of small steps (8-14 for a character or prop). For each step: say one short line in chat about what you are adding, then `live_run_script` with a `step` title (`new_build: true` on the first step only). The user sees the Blender status bar, the highlighted new objects, the model kept in frame, and a timeline of snapshots in the RuXt panel. Then look at the result (the returned `created` list, or `live_screenshot`) and fix anything wrong in the next step.
6. `live_review`, fix problems, then `live_deliver` (saves, final image, optional turntable and exports, SUMMARY.md). `validate_output` on the .blend if you want a header check.
7. Report the project id, file name and what was built. Say plainly if anything failed or was skipped.

## Long jobs (a character, a scene, anything over about 10 steps)
- Your tool budget per turn is large (up to 80 calls) but not unlimited. Write the plan with `build_plan` at the start and mark steps `done` as you go (update every few steps, not every call), so work can resume.
- If the user says "continue", or the previous turn ended early: call `live_build_status` first, read the plan and the finished steps, check the scene with `live_scene_info`, and carry on from the first step not done. Never start over, never rebuild parts that exist.
- Check cadence: after the main shapes exist call `live_views` and `live_inspect`; again after materials; again before finishing. Between those, rely on the `created` list of each step. Fix problems in the next step.
- Save with `live_save` after major milestones (body done, colors done, rig done, animation done), so a crash loses little.
- If you are close to your tool budget, stop at a clean point: save, update the plan, and tell the user to reply "continue".
- For humans/characters read `blender-human`, for colors `blender-materials`, for rigging and motion `blender-animation`.

## Headless workflow
`create_project` → staged `run_script` (use `open_file` after the first stage, `save_as` every time) → `scene_info` → `render_preview` → `validate_output` → report.

## bpy tips (write fresh code each time, these are only reminders)
- Name everything you create (`obj.name = "Table_Top"`) and put it in a collection, so later edits can find it. Use `bpy.data.objects.get(name)` to reuse instead of duplicating on re-run.
- Make scripts safe to run twice: check for an existing object or material first.
- Prefer `bpy.data` API calls and `bmesh` over `bpy.ops` where possible; operators depend on the active context and fail more often. If you use an operator, make sure the object is active and in Object Mode.
- Units are metres by default; give real-world sizes (a door is about 2.0 high). Apply scale (`transform_apply`) before booleans or bevels.
- Modifiers beat destructive edits: Bevel, Subdivision Surface, Mirror, Array, Solidify, Boolean. Keep them on unless the user wants them applied.
- Materials: Principled BSDF (`use_nodes = True`), set Base Color, Roughness, Metallic; for procedural looks add Noise, Voronoi, Color Ramp, Bump nodes. Set `viewport_display` colour too so solid mode looks right.
- Lighting: a three-point rig (key, fill, rim) or an HDRI-free sun plus area light is enough; set light `energy` sensibly (area lights in the hundreds of watts, sun 2-5).
- Camera: place it, point it with a `TRACK_TO` constraint on an Empty or object, set `scene.camera`, then frame the subject.
- Animation: set `scene.frame_start/end`, insert keyframes with `keyframe_insert`, and set interpolation deliberately. Blender 5.x has no `action.fcurves`; see `blender-animation`.
- Render settings: Eevee for fast previews, Cycles for final quality with a low sample count first. Engine identifiers differ by version (`BLENDER_EEVEE` / `BLENDER_EEVEE_NEXT`): read the enum.
- Version differences matter: if a call fails with an attribute error, read the error, check the Blender version from `live_status`, and adapt.

## Rules for scripts
- Scripts may only write inside the project folder, cannot start programs and have no network. If a guard error appears, change the approach; do not try to get around it.
- Keep scripts short so a failure points at one stage. If a script fails, read the error and traceback, fix that cause, and run again; do not repeat the same script.
- Never delete or overwrite what the user made by hand unless they asked. Tell the user what you are about to change when it touches their objects.
- Never say work is saved, rendered or done unless the tool result confirms it. If a screenshot shows something different from what you intended, say so and fix it.
