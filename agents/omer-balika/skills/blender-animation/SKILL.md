---
name: blender-animation
description: Rig a character with Rigify and animate it (keyframes, walk cycle, loops) in Blender, including the Blender 5.x animation API
---

# Rigging and animating (checked on Blender 5.3)

## Fast path with tools (use this first)
1. Build the body to the metarig joints (`live_metarig_joints`, see `blender-human`), apply its modifiers, make sure it is ONE mesh named clearly (for example `Body`).
2. `live_rig_human(body: "Body")` fits Rigify, generates the rig (`rig`) and binds the mesh. Read `warnings`; `deform_test_vertices_moved` should be in the hundreds and `unweighted_vertices` 0.
3. `live_animate(preset: "walk" | "idle" | "wave")` keys the controls (walk and idle loop). Options: `frames`, `strength`, `forward`.
4. Check the motion: `live_filmstrip(frames: [1, 7, 13, 19], view: "right")` for a walk, `view: "front"` for a wave.
5. Show it: `live_playblast` makes an MP4 the user plays in the RuXt panel; `live_play` plays the timeline in the user's Blender; `live_set_frame` shows one frame.
6. Customise afterwards with your own keyframes in `live_run_script` (the manual section below), then `live_playblast` again. `live_animation_info` lists what is animated.
7. Save (`live_save`) after the rig and after the animation.

## Manual way (custom rigs, non-human things, refinements)

## Rig a human (Rigify, auto weights)
1. The character must be ONE mesh (see `blender-human`), standing at z = 0 in the metarig's A-pose, in Object Mode, with scale applied.
2. Enable Rigify: `bpy.ops.preferences.addon_enable(module="rigify")`.
3. Add the human metarig: `bpy.ops.object.armature_human_metarig_add()`. Scale it so its height matches the body (`meta.scale = (body.dimensions.z / meta.dimensions.z,) * 3`), apply the scale, and move/rotate bones in Edit Mode only if joints are far off (elbow and knee positions matter most).
4. Generate the control rig: select the metarig, make it active, `bpy.ops.pose.rigify_generate()` (about 6 seconds). It creates an object named `rig`.
5. Bind: select the body mesh, then the `rig` (rig ACTIVE), `bpy.ops.object.parent_set(type="ARMATURE_AUTO")`. Check `len(body.vertex_groups)` is large and the mesh has an ARMATURE modifier.
6. Test: move a control (for example `rig.pose.bones["hand_ik.L"].location = (0, 0, 0.3)`), look with `live_views`, then reset it. If parts do not follow, the parts were separate objects: join the body parts first (`bpy.ops.object.join()`), or parent loose parts (hair, clothes) to the matching bone with Bone parenting.
Useful controls: `root`, `torso`, `hips`, `chest`, `head`, `hand_ik.L/.R`, `foot_ik.L/.R`, `upper_arm_fk.L/.R`, `forearm_fk.L/.R`, `thigh_fk.L/.R`, `shin_fk.L/.R`. Arms and legs start in IK; move `hand_ik` / `foot_ik`. Bones are posed with `rig.pose.bones[name]`; set `rotation_mode = "XYZ"` before writing `rotation_euler`.

## Keyframes
- Frame range: `sc.frame_start, sc.frame_end = 1, 48`; `sc.render.fps = 24`.
- Objects: set the value, then `ob.keyframe_insert("location", frame=f)`. Pose bones: set `pb.location` / `pb.rotation_euler`, then `pb.keyframe_insert("location", frame=f)` or `"rotation_euler"`.
- Look at a frame with `sc.frame_set(f)`.
- **Blender 5.x has no `action.fcurves`.** Use the layered path:
  `cb = ob.animation_data.action.layers[0].strips[0].channelbag(ob.animation_data.action_slot); fcs = cb.fcurves`
  (for a rig: `rig.animation_data`). Then per fcurve: `kp.interpolation = "BEZIER"`, `kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"`, and for loops `fc.modifiers.new("CYCLES")`.
  Wrap this in `try/except` and fall back to `action.fcurves` on Blender 4.x.

## Good animation, simply
- Pick the loop length first (walk cycle 24 frames = 2 steps per second at 24 fps; run 16; idle breathing 48-96).
- Walk cycle poses on `foot_ik` / `hand_ik` / `torso` / `hips`: contact (frame 1: feet far apart), down (6), passing (12), up (18), contact mirrored (25 = frame 1 of the loop). Move the hips up/down ~3 cm, rotate the chest opposite to the hips ~5 degrees, swing the arms opposite to the legs, keep feet planted (no sliding).
- Make the last keyframe equal the first so it loops, and add CYCLES modifiers.
- Wave / simple gestures: rotate `upper_arm_fk` / `forearm_fk` in 3-5 keys with ease in/out.
- Keep each animation as one `live_run_script` step with a clear title ("Walk cycle: contact and passing poses"), then check by `sc.frame_set` on 3-4 frames and `live_views`/`live_screenshot` each.

## Showing it
- `live_render` with `animation: true` writes a PNG frame sequence to `previews/<name>/`. Set the range first, and use a low resolution and EEVEE/Workbench for previews.
- The user can press Space in Blender to play the timeline.
- Non-human objects (a ball, a door, a camera): keyframe the object itself; for a camera move, keyframe location/rotation and set `scene.camera`.
