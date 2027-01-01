# Studio | Soma Beta 23

Studio accepts a UTF-8 JSON scene or a local OBJ mesh. A single native renderer draws all Studio projects. The engine supplies the shaders. Use Python 3.11 on 64-bit Windows with Direct3D 11 and the packages in requirements.txt. Put FFmpeg and FFprobe on PATH for movies. Extract to a short path. Work with trusted local source files.

## Agent procedure

1. Read the user brief. Identify the required objects, surfaces, motion, frame rate and framing. Load an existing local OBJ directly for a first check. A more specific composition needs scene data.
2. Read the JSON response from the capabilities command. Select only supported operations and material names.
3. Put one scene.json file with the local meshes and images in a writable project folder. Use a fresh output name. For automatic framing and three rectangular lights, omit camera and lights. The engine frames the bounds of non-plane objects. A plane counts only if no other shape exists.
4. Use frame to inspect a hard view. Use movie for moving cameras or rigid bodies. Review the first, middle and final image of the actual export. Use inspect on a PNG to check for exposure faults. Compare two equally sized frames from the same camera and time with compare.
5. Read the exit status and the JSON output. A failure to load, build, render or pass the image check returns a nonzero exit code. Inspect warnings separately. A technical pass cannot measure creative quality.
6. Use build to keep an editable native scene. A build generates main.scene and a fixed set of shader files. Use check on the output folder to verify compiled bindings and file hashes. It checks the built inputs. If the editable JSON or the source images change, create a fresh build.

~~~powershell
py -3.11 -B soma.py capabilities
py -3.11 -B soma.py new Study
py -3.11 -B soma.py frame Study/scene.json --out Study/preview.png --quality proof --width 960
py -3.11 -B soma.py frame Examples/Studio/Form.obj --out auto.png
py -3.11 -B soma.py frame Examples/Studio/Optics.json --width 1920 --samples 96 --out camera.png
py -3.11 -B soma.py movie Examples/Studio/Form.json --width 1280 --rate 24 --out spin.mp4
py -3.11 -B soma.py build Study/scene.json --out Study/Build
py -3.11 -B soma.py check Study/Build
py -3.11 -B soma.py inspect camera.png
~~~

## Data contract

Units are consistent world units. Positive Y points up. A new project contains one editable data file. A minimal scene is shown below.

~~~json
{
  "frames": 72,
  "objects": [
    {"shape":"box","size":[1.6,1.2,1],"bevel":0.08,"position":[0,0.6,0],"material":"brass",
     "motion":{"axis":[0,1,0],"degrees":65}},
    {"shape":"plane","size":[200,200],"material":"stone"}
  ]
}
~~~

| Key | Behavior |
|---|---|
| objects | Use 1 to 10,000 objects. The whole scene may contain up to 1,000,000 triangles. |
| shape | Use box with size [x,y,z], plane with size [x,z], sphere with radius, cylinder with radius and height, or torus with radius and tube. Cylinders and rings use the Y axis. Set bevel for a box or cylinder. Curved meshes use segments from 3 to 512. |
| lathe and mesh | The lathe shape revolves a profile of [radius,y] pairs. The mesh shape needs file with a local OBJ path. Preserve UVs and normals in the source. Assign materials in JSON. Studio ignores MTL files. |
| position, rotation, scale | Each object accepts vectors of three values. Scale also accepts a positive scalar. Apply scale first, then rotation in degrees around X, Y and Z in that order. Apply position last. |
| motion | Set translate to the total displacement, axis to a world direction, degrees to the total angle and pivot to the initial centre of rotation. The default pivot is the object position. Rotation precedes translation. Time runs linearly. Identical motion records share a tree. Up to 16 groups include all static objects. |
| material | Set a preset name, a name from the materials dictionary, or a record with preset and overrides. Color accepts #RRGGBB or three linear values from 0 to 1. Set metallic, roughness, transmission, coat, ior, emission, pattern, scale, variation and texture as needed. The texture is a local color image. Use up to 16 sets of color, normal, roughness, metal and ambient occlusion maps. See [surface maps](Mapsets.md). |
| camera | Set eye and target as vectors. Set fov in vertical degrees. Aperture is a lens radius and focus is a distance. Optional end_eye, end_target and end_fov interpolate over time. Orbit is the total Y rotation in degrees around the target. Use lower-case keys. |
| lights | Supply up to eight records. Each needs position. Color defaults to white. Power is linear intensity with inverse-square falloff. Use radius for a round source. For a single-sided panel, set size to [width,height] and target to the point it faces. The optional up vector sets panel orientation. Do not use radius with size. An empty array removes all direct sources. |
| world | Set top, bottom, strength, rotation and optional image. Use a latitude-longitude PNG or JPEG. Radiance HDR input requires opencv-python. Rotation is in degrees. |
| frames, shutter | Choose 1 to 20,000 frames. Indices start at zero. Shutter is the fraction of a frame open for motion blur, from 0 to 1. Use --first and --last for an inclusive movie range. Use --rate for frame rate, including fractions. |
| samples, bounces | Cinema uses 48 rays per pixel for the initial image samples and up to three further surface interactions per sample by default. Use 1 to 512 samples and 0 to 8 additional bounces. Proof uses six samples and two bounces unless overridden. |
| exposure, denoise | Exposure is in stops. Denoise ranges from 0 through 3. A value of 0 disables the image filter. Indirect light limits remain active. |

## Scope

The GPU traces triangles with a bounding volume hierarchy. It samples area shadows, reflected and refracted rays and diffuse indirect light. GGX controls the direct specular highlights. The renderer approximates rough reflections and visibility of finite lights. It limits very bright indirect light to reduce specks. The intensity limits can remove legitimate highlights. Shadow rays now use a straight connection to the light through up to 16 interfaces. The estimator applies Fresnel losses and tint. Use closed solid objects. Camera paths track up to four nested media with a limited bounce budget. The method does not resolve focused caustics, complex overlaps, absorption by distance or all effects of curved interfaces.

The preview checks reject nearly uniform images. For a movie they sample the start, middle and end. If all samples show the same severe exposure error, the renderer tries one adjustment up to one stop. It accepts the change only when all measured values improve. Use --lock-exposure to disable adjustment. These checks can miss other faults and can reject a deliberate blank frame.

Use this route for rigid geometry. A bare OBJ receives a matte surface. Studio does not infer the shape of hidden objects from a film or generate character acting. The new surface program only applies to Studio projects. The standalone renderer uses a new sampling indexed instruction that puts the zero-based sample number in constant buffer b0, float 42. Existing scenes retain their original value by default.

