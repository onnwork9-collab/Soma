# Studio surface maps

Use these fields in a material record. A material record is a JSON object in the materials dictionary or in the material field of an object. Supply local image paths relative to the project file. Each mesh needs UV coordinates that place the images on the surface. Use one material per object.

~~~json
{
  "preset": "leather",
  "color": "#FFFFFF",
  "texture": "maps/brown-color.png",
  "normal_map": "maps/brown-normal.png",
  "roughness_map": "maps/brown-roughness.png",
  "metallic_map": "maps/brown-metallic.png",
  "ao_map": "maps/brown-occlusion.png"
}
~~~

The example shows the input fields. Supply your own maps. All five images are optional. To use only the procedural leather surface, set material to "leather".

| Field | Input | Effect |
|---|---|---|
| texture | sRGB colour | Multiplies the material colour in linear light. Use white for the source colour alone. |
| normal_map | Linear RGB | Perturbs the normal in the surface tangent frame. Use OpenGL orientation with positive green along increasing V. The neutral value is (128, 128, 255). |
| roughness_map | Linear grayscale | Replaces the roughness value. Black gives the minimum roughness of 0.025. White gives 1. |
| metallic_map | Linear grayscale | Replaces metallic. Use white for exposed metal and black for nonmetals. |
| ao_map | Linear grayscale | Controls ambient occlusion. It attenuates secondary paths. White leaves a path unchanged. |

## Practical limits

Use separate grayscale images for roughness, metal and occlusion. Split packed source images into separate files before use. The packer accepts up to 16 distinct combinations of paths and up to 32 million source pixels per image. It resamples each image to a square tile of 1024 by 1024 pixels. The final channels use eight bits. Prefer PNG files. Avoid colour profiles or gamma encoding in data maps.

The shader derives the tangent and bitangent from the triangle edges and UV coordinates. Mirrored UVs retain their handedness. A triangle with degenerate UVs ignores its normal map. UVs repeat at integer boundaries. Triangles with no valid UVs cannot display a full image. The shader samples one texture resolution. Check fine detail for flicker in distant views.

The leather model uses a cellular relief pattern and fine grain. The brushed pattern uses directional grooves and an anisotropic direct highlight. The highlights extend farther across the grooves than along them. Secondary reflections retain the engine's isotropic approximation. These presets are artistic starting points. They contain no measured surface scans.

## Runtime layout

Three aligned atlases use the same tile index. Slot t0 holds the sRGB colour atlas. Slot t4 holds linear normals. Slot t5 holds ambient occlusion in red, roughness in green and metallic in blue. The eighth material row holds the tile index, grid width, bit mask and a reserved zero. The first five bits indicate colour, normal, roughness, metallic and occlusion in that order. A tile index of -1 selects the procedural defaults.

Run the CPU checks from the engine folder.

~~~powershell
py -3.11 -B Tests/test_maps23.py
py -3.11 -B Tests/test_materials22.py
~~~

These checks cover the input data and packing. Inspect the rendered image separately.

