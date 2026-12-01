---
name: blender-planning
description: How to handle ANY Blender design request end to end - classify the task, write a brief and plan, build in phases, review, deliver
---

# The pipeline for every task

Whatever the user asks for (a chair, a dog, a human, a car, a living room, a forest, a short animation), work in these five stages. Do not skip the first and the last two.

1. **Understand**: classify the task, write the brief.
2. **Plan**: phase checklist for that kind of task, saved with `build_plan`.
3. **Build**: phase by phase, small visible steps (see `blender-design`), checking as you go.
4. **Review**: `live_review`, fix problems.
5. **Deliver**: `live_deliver`, then tell the user what they got.

## 1. Understand
Pick ONE task type. It decides the checklist, the size range and the review rules:

| type | examples | rule of thumb |
|---|---|---|
| `object` | chair, lamp, sword, house, car, tree, vase | one thing, real-world size, rests on z = 0 |
| `character` | human, robot, elf, cartoon person | one connected body, rig-ready if it must move |
| `animal` | dog, cat, horse, bird, dragon | one connected body, 2 or 4 legs, tail, ears |
| `interior` | bedroom, kitchen, office, shop | closed room, furniture placed on the floor |
| `environment` | forest, street, village, desert, island, city block | many objects, ground, sky, instanced repeats |
| `animation` | walk, bouncing ball, camera fly-through, opening door | motion over time, frame range, preview video |
| `other` | anything else (abstract art, logo, product render) | use judgement; still review and deliver |

If a request mixes types (a dog running through a forest), the biggest piece sets the type (`environment`) and the rest become phases or assets inside it.

### The brief (write it down in the plan)
- **goal**: the user's request in one sentence.
- **style**: `stylized` (clean shapes, flat or simple colors; the default), `low-poly`, `cartoon`, or `realistic` only if the user says so. Procedural modeling cannot reach photoreal quality; say that honestly if they ask for it and aim for the best stylized version.
- **scale**: real-world metres (person 1.7 m, door 2 m, chair seat 0.45 m, room 3 x 4 m, tree 6 m).
- **subjects**: the things to build, as a short list.
- **assumptions**: every choice you made for them (colors, number of items, time of day, level of detail).
- **deliverables**: default = saved .blend + a final image. Add a turntable video for any single subject, a preview video for animations, exports (glb/fbx/obj) if they mention a game engine, web or 3D printing.

### Ask or assume?
Assume. Fill the gaps with sensible defaults, list them as assumptions in your first reply, and keep going: the user can change anything afterwards. Ask ONE short question only when any choice you make would probably be wrong and costly (for example "design something" with no subject at all). Never ask a list of questions.
If the scene already has content (`live_scene_info`), the brief covers only the new work and you keep what is there.

### How big a job is it?
Aim for a clean, finished stylized result, not endless detail. Typical effort (live steps): object 8-20, character 15-30, animal 15-30, interior 20-35, environment 25-45, plus 6-10 for animation. If the subject is large, build the main parts first (blockout), deliver that, and offer more detail ("continue") instead of overrunning your budget.

## 2. Plan
Call `build_plan` once, right after the brief: `{goal, type, style, scale, subjects, assumptions, phases: [{name, steps: [{title, status}]}], acceptance, deliverables}`. Use the checklist for the task type, trimmed to the request. Mark steps `done` as you go (every few steps). It is what makes "continue" work.

### Phase checklists
- **object**: Blockout (main volumes at real size) -> Secondary forms (bevels, legs, handles, openings) -> Details -> Materials -> Light + camera -> Review -> Deliver.
- **character / animal**: Joints plan (`live_metarig_joints` first if it must move; see `blender-human`) -> Body -> Head and face -> Hands/feet or paws -> Extras (hair or fur cues, ears, tail, clothes, accessories) -> Materials (see `blender-materials`) -> Review -> Rig + animate if asked (see `blender-animation`) -> Light + camera -> Deliver.
- **interior** (see also `blender-environment`): Room shell (floor, walls, ceiling, door and window openings) -> Large furniture -> Small props -> Materials -> Lighting (window light + lamps) -> Camera -> Review -> Deliver.
- **environment**: Ground (`live_terrain`) -> Reusable kit (build 3-6 asset types ONCE: tree, rock, house, lamp post, bush) -> Hero asset (`live_snap_to_ground`) -> Layout and secondary scatter (`live_scatter`) -> Materials -> Camera (`live_camera_frame`) -> Lighting (`live_lighting`, after the camera) -> Review -> Deliver. Details and rules in `blender-environment`.
- **animation**: Subject (+ rig) -> Timing (frame range, fps, loop?) -> Key poses -> Preview (`live_filmstrip`, `live_playblast`) -> Polish -> Deliver.

## 3. Build
Follow `blender-design` (small steps with titles, one line of narration each, `live_views` after the main shapes). Extra rules for big scenes:
- **Build once, instance many**: make one tree, then `copy = tree.copy(); collection.objects.link(copy)` for the rest. Do NOT copy the mesh data (`copy.data = tree.data.copy()` would triple memory); linked copies share it. Group by collection (`Ground`, `Trees`, `Props`).
- Use `random.Random(seed)` so a re-run gives the same layout; vary rotation (z), scale (0.8-1.2) and position; keep objects off each other.
- Build in dependency order: ground first, then things standing on it. Put everything on the ground (z = ground height).
- Keep a scale reference in mind: person 1.7 m. Check sizes with `live_inspect` after the first assets.
- Keep triangle counts low: Subdivision 1-2, modest cylinder/sphere segments (16-24) for repeated assets.

## 4. Review
- After the main build: `live_review(type)`. Fix every `fail`. Fix each `warn` or have a reason to leave it.
- After materials and lighting: `live_review` again, plus `live_views` to look at it.
- At most two fix rounds per phase; then move on and mention what is left.
- Typical fixes: parts floating (move them to touch), nothing on the ground (move the model to z = 0), no material (assign one), no light/camera (add them), camera not framing (aim it), default names (rename).

## 5. Deliver
`live_deliver(project_id, name, type, turntable: true for single subjects, exports: [...])`. It saves the .blend, reviews, renders the final image, makes the video and exports, and writes SUMMARY.md. Then tell the user, in their language: what was built, the assumptions you made, the files (with where they are), anything the review still flags, and one or two concrete ways to improve it next ("more detail on X", "change the color", "animate it"). Never claim a file exists unless the tool result lists it.
Notes: a render with the Workbench engine ignores node colors and uses each material's `diffuse_color`; set both (see `blender-materials`) or use Eevee for the final image.
