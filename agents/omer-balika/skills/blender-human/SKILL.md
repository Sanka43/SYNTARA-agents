---
name: blender-human
description: Build a stylized human (or any biped character) in Blender that is one connected body, correctly proportioned, ready to color and rig
---

# Building a human

Use this when the user asks for a human, person, man, woman, boy, girl, character or any biped. Plan 12-20 steps and write the plan down with `build_plan`.

## If the human will be rigged or animated: build to the metarig
Call `live_metarig_joints(height)` FIRST. It returns where Rigify's human rig expects every joint (feet at z = 0, facing -Y, centred on x = 0, left side listed, mirror x for the right). The pose is an A-pose: arms slope down, not a T-pose. Put the vertices of your Skin skeleton exactly at these points (spine and neck chain, `shoulder.L` tail, `forearm.L` head = elbow, `hand.L` head = wrist, `thigh.L` head, `shin.L` head = knee, `foot.L` head = ankle, `toe.L`). Then `live_rig_human` fits perfectly and the weights are clean. A body in a different pose than the rig gives bad deformation.

## Approach that works (checked on Blender 5.3)
Do NOT stack separate spheres and cylinders: the parts float, joints break and the rig cannot deform it. Build ONE connected body from a stick-figure mesh and a **Skin modifier**:
1. Make a mesh with only vertices and edges for the skeleton: pelvis, waist, chest, neck, head, shoulder -> elbow -> wrist -> hand (both sides), hip -> knee -> ankle -> toe (both sides), using the joint points above when it will be rigged. `me.from_pydata(verts, edges, [])`.
2. Add `ob.modifiers.new("Skin", "SKIN")`. Set a radius per vertex through `me.skin_vertices[0].data[i].radius = (rx, ry)` and mark the pelvis `data[0].use_root = True`. Thick at the pelvis/chest/thigh (about 0.15, 0.17, 0.095), thin at the neck, wrist, ankle (about 0.06, 0.045, 0.05); head top about 0.10.
3. Add `SUBSURF` (levels 2). Apply both modifiers (`bpy.ops.object.modifier_apply`, object active) when the shape is right. Check `live_views`.
4. Refine: shape the head (a sphere joined or sculpted by moving vertices with a proportional falloff), add hands, feet, ears, nose, eyes, mouth, hair, clothes as separate objects that visibly touch the body.
Left/right: build the left side and mirror it (name parts `Arm_L` / `Arm_R`, `Leg_L` / `Leg_R`) so `live_inspect` can check symmetry.

## Proportions (adult, about 7.5 heads tall; height H)
- Head height = H / 7.5. Shoulder width about 2 head-widths. Neck about 1/3 head.
- Crotch is at about half of H. Wrists reach the crotch when the arms hang down. Elbows at waist height. Knees at about H/4. Feet as long as a head is tall.
- Eyes halfway down the head. Hands about as large as the face.
- Stylized or cartoon: enlarge the head (5-6 heads tall), shorten the limbs, keep the same attachment points. Child: 5-6 heads.
- Typical adult metres: H 1.75, head 0.23, shoulders 0.45, arm (shoulder to wrist) 0.6, leg 0.9. Put the feet on z = 0 and face the model toward -Y (Blender's front view looks along +Y).

## Check your work
- After the body exists: `live_views` (front, right, top, iso) and `live_inspect`. `floating_parts` must be empty, `asymmetric_pairs` empty, `overall.lowest_z` about 0, `overall.height_z` about H.
- Fix by moving the listed parts or rebuilding that one part; do not start over.

## Order of work
1. Plan (`build_plan`). 2. Skeleton + Skin body. 3. Head and face. 4. Hands and feet. 5. Hair. 6. Clothes. 7. Materials and colors (see `blender-materials`). 8. Lighting and camera. 9. Rig and animate (see `blender-animation`) only if the user asked. Apply the Skin/Subsurf modifiers before rigging. 10. Save.
