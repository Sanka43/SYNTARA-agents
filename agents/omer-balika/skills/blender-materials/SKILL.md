---
name: blender-materials
description: Color and material recipes for Blender models (skin, hair, cloth, metal, eyes) with correct color values
---

# Colors and materials

## Making colors that match what the user asked for
- `Base Color` takes LINEAR values. A hex like #e8b796 must be converted from sRGB first, otherwise everything looks washed out:
  `lin = (c/12.92) if c <= 0.04045 else ((c+0.055)/1.055) ** 2.4` for each of r, g, b in 0..1. Write a tiny helper in the script.
- One material per color, named for what it is (`Skin`, `Hair_Brown`, `Shirt_Red`). Reuse with `bpy.data.materials.get(name)` so re-running a step does not make `Skin.001`.
- Assign with `ob.data.materials.clear(); ob.data.materials.append(mat)`; use several slots for one object with several colors (assign by `polygon.material_index`).
- Set `mat.diffuse_color` to the same color too, so Solid shading and the Workbench render engine also show it (Workbench ignores node colors).

## Seeing it
Colors only appear in the viewport with **Material Preview** shading. A fresh live session already uses it. For a check, call `live_screenshot` or `live_views` with `shading: "MATERIAL"`.

## Recipes (Principled BSDF, `m.use_nodes = True`)
- Skin: Base Color from the skin tone, Roughness 0.5, Subsurface Weight 0.1-0.2 with a warm Subsurface Radius (1.0, 0.4, 0.25). Slightly pink Subsurface Color. Keep it matte, no Metallic.
- Hair: dark/brown base, Roughness 0.4, add a little Anisotropic (0.3) if available. Use a curve/mesh cap with a Subsurf modifier for simple stylized hair; Hair particle systems are slow and fragile.
- Cloth: Roughness 0.8-0.9, Metallic 0, Sheen Weight 0.2-0.5 for soft fabric. Jeans: dark blue with a Noise-driven Roughness variation.
- Leather/plastic: Roughness 0.3-0.5. Metal: Metallic 1.0, Roughness 0.2-0.4. Glass: Transmission Weight 1.0, Roughness 0.0-0.1, IOR 1.45.
- Eyes: white sphere (Roughness 0.1), a smaller colored iris disc or sphere cap slightly in front, black pupil, tiny white highlight sphere. Eyes make a character feel alive, so do not skip them.
- Emission (lights, screens): Emission Color + Emission Strength 2-10.

## Procedural variation (when the user wants "realistic" or textured)
Noise Texture or Voronoi -> Color Ramp -> Base Color or Roughness; Bump node from the same noise for tiny surface detail. Keep node counts small.

## Scene look
- Background: world color a mid-dark neutral or the user's choice (`bpy.context.scene.world.use_nodes = True`, edit Background Color/Strength).
- Three lights: key (area light 300-800 W at 45 degrees front-left), fill (area, half strength, opposite side), rim (spot behind). Sun lamps: 2-5.
- Eevee for previews. The engine identifier differs between Blender versions (`BLENDER_EEVEE_NEXT` in 4.2-4.x, plain `BLENDER_EEVEE` otherwise): read `bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items` before setting it.
