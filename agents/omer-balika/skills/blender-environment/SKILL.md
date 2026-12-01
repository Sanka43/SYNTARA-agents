---
name: blender-environment
description: Build outdoor scenes and rooms with many objects - terrain, reusable assets, scattering, lighting presets and camera framing (tools checked on Blender 5.3)
---

# Environments (many objects)

Use this for forests, islands, villages, deserts, streets, parks, and for rooms. The trick is: **build a few assets once, then place many copies with rules.** Never model fifty trees by hand.

## Outdoor workflow (about 25-40 steps)
1. **Plan** (see `blender-planning`): type `environment`, style, size in metres, mood (day, golden hour, night), the hero subject (a house, a lighthouse, a campfire) and the kit (tree, rock, bush, ...).
2. **Ground**: `live_terrain`.
   - `size` 80-200 m for a small scene (a village clearing 100 m). `height` about 5-10% of the size.
   - Buildings need level ground: `flat_radius` (about the building footprint x 2) and optionally `flat_height`.
   - Island: `island: true` and `water_level: 0`. The sea plane is huge so the horizon looks right; it is left out of framing automatically.
   - `palette`: grass, island, desert, snow, rock. The color follows the height. Same `seed` gives the same land.
3. **Build each kit asset once** with `live_run_script` as ONE object tree: a main object plus child parts (trunk + crown, wall + roof). Parent the parts (`child.parent = main; child.matrix_parent_inverse = main.matrix_world.inverted()`). Put it away from the scene (for example at x = 300) or at the origin, and give every part a material. Keep it low-poly (12-16 segments, ico-sphere subdivisions 2).
4. **Hero assets** (the house): build, then `live_snap_to_ground(objects: ["House_Walls"], target: "Terrain", offset: -0.15)` so it rests on the ground (offset slightly negative = a little sunk in).
5. **Scatter** with `live_scatter` (see rules below): trees, then rocks, then small things.
6. **Camera**: `live_camera_frame(subjects: [...], shot: "hero")`. Name what matters, objects or collection names, for example `["Trees", "House_Walls"]`; do not frame the endless sea. Add `thirds` or `depth_of_field` if wanted.
7. **Lighting AFTER the camera**: `live_lighting(preset)`. It puts the sun over the camera's shoulder so the shot is lit from the side/front, not into the lens. Presets: `outdoor_day`, `golden_hour`, `night`, `studio`, `interior`. Use `strength` to brighten or dim.
8. **Review and deliver**: `live_review(type: "environment")` (everything must rest on the ground or on something), `live_views` (top and iso show gaps and clumps), then `live_deliver` (`turntable: true` for a showcase video).

## Scatter rules that work
- `sources`: object names of the assets (several = variety; each copy picks one). The copies share mesh data, so 300 trees are cheap. Add `hide_source: true` so the template does not sit in the scene.
- `target`: the ground (default `Terrain`). Copies are dropped onto its surface, bottom of the asset on the ground.
- `count`: ask for what you want; the result tells you how many fit and WHY others were rejected (`slope`, `spacing`, `keepout`, `height`). If `placed` is much lower than `requested`, loosen the rule that rejected most (lower `min_height`, raise `max_slope_deg`, lower `min_distance`, shrink `avoid_margin`).
- Trees: `max_slope_deg` 25-30, `min_distance` about the crown width, `min_height` just above the beach (for an island with sea at 0 use 0.8-1.5), `min_scale` 0.7, `max_scale` 1.4, `avoid: ["House_Walls"]` with `avoid_margin` 3.
- Rocks: `sink` 0.2-0.3, `align_to_normal` 0.5-0.7, `max_slope_deg` 60, scale 0.5-2.2.
- Small clutter (flowers, grass tufts): many copies (300-1500), small, `min_distance` small; keep the asset to a few triangles.
- `area: [cx, cy, radius]` limits a group to a disc (a grove, a field, a path edge). `seed` changes the layout; reuse a seed to repeat it.
- Put each kind in its own `collection` (Trees, Rocks, Flowers); you can hide or delete a whole kind later.
- Budget: `live_review` warns past about 3 million triangles for environments. Count roughly: copies x triangles of the source.

## Rooms and interiors
- No terrain. Build the shell first (floor, 4 walls, ceiling, door and window openings) at real size (room 3-5 m, ceiling 2.4-2.8 m), then big furniture (bed, sofa, table), then small props. Put everything on the floor (`live_snap_to_ground` with the floor as target or no target for z = 0).
- Repeat items (chairs, books, bottles) with linked copies (`ob.copy()`; do not copy the mesh data) or `live_scatter` with `area` on the floor.
- `live_lighting("interior")` adds a ceiling panel and two soft fills sized to the room; the camera should sit inside (a wide lens 18-28 mm via `live_camera_frame` `focal_length`, `shot: "wide"`).
- Windows: cut or leave openings and add a bright emissive plane or a sun outside for daylight.

## Mood and color
- Day: blue sky, warm sun, saturated greens. Golden hour: low warm sun, longer shadows. Night: `night` preset, plus a few warm emissive windows or lamps. Remember the default filmic tone mapping softens colors: pick richer colors than you think you need.
- Keep a clear focal point (the hero asset), leading shapes, and a simple foreground / midground / background.

## Checks before you finish
`live_review` environment: no `grounded` failures, materials everywhere, light and camera present, camera frames the subject. `live_views` top view: no big empty patches or clumped trees; iso view: nothing floating, nothing buried.
