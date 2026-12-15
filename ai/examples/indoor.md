# Indoor example: one capture, two kinds of scene

A recorded indoor tour contained 2,708 color MJPEG images at a nominal 3 fps and 180,669 IMU samples in four RBR1 segments. No recorded trajectory or measured depth was available. The structural reader passed, but source completeness was unknown. This is a prior project, **not** the output of running one toolkit command. No customer recordings, coordinates or trained assets are included.

## Which choices mattered

- Use `neo.py inspect` to check channel counts before looking for a trajectory. Reuse a verified export, or run `neo.py export` once. Compare `neo.py preview` images against the original payload and timestamp in `records.jsonl`. Look for repeated views from separate passes and motion between neighboring frames. An IMU count does not make a pose track.
- The saved Double Sphere calibration was for 544×640, while the color images were 1080×1280. The initial color projection was checked against visible edges, then fisheye intrinsics were refined with the camera poses. Tracking used temporal neighbors plus retrieved revisits, geometric filtering, global positioning and joint refinement. The result had 1,082 registered views, 35,804 sparse landmarks and a mean reprojection error of 0.698 px. This is an image residual, not a dimensional tolerance. The smaller `sparse.py` example uses pinhole crops instead and is suitable for testing a subset.
- Compare visual relative rotations to integrated gyro measurements. Estimate gravity from multiple quieter intervals, check against the floor and compensate the camera lever arm. In this case integrated accelerations and visual motion over several windows gave consistent scale estimates; the scale was applied once. Without external measurement the scene was still not suitable for metrology.
- One geometry reference used depth estimates aligned to triangulated observations and multi-view fusion. Separately, 794 posed, rectified views were used for a Gaussian reconstruction. A Brush 0.3.0 run used a 644-pixel resolution ceiling, SH degree 1, a 1.52 million splat cap and 16,500 steps. These values reflected a particular memory and time budget. They are not recommended defaults. A historical invocation, using your own prepared posed data and a new output folder, is:

```text
brush_app POSED_DATA --max-resolution 644 --sh-degree 1 --max-splats 1520000 --total-steps 16500 --export-every 5500 --growth-stop-iter 12500 --growth-grad-threshold 0.000018 --growth-select-fraction 0.13 --refine-every 215 --lr-coeffs-dc 0.004 --lr-mean 0.000012 --lr-mean-end 0.00000085 --export-path NEW_FOLDER --seed 1210
```

Check your binary's help first. The trainer needs camera poses, not an unparsed TAR. Here, 11 of 14 visual comparison views were also training images. They were useful for alignment review, **not** a held-out quality benchmark. For a new job reserve separate views before training.

## From evidence to editable geometry

A second result reconstructed the layout as editable geometry, not converted Gaussian ellipsoids. Start from a plan and a few known views; replace approximate shapes with named parts and materials. Inspect at normal eye level as well as from above. Cross-review from the opposite direction corrected blinds mistaken for walls, a glass doorway, desk orientations, missing furniture and the printed side of a calibration board. A second capture was useful only after alignment; objects can move between sessions.

Keep the observations, corrections and inferred surfaces distinguishable. For a web tour, use a separate delivery copy, review embedded textures and metadata, and verify each camera and the uninterrupted route on the target browser. The small `plan.json` and `build_scene.py` illustrate the editable file format, not this building. The packaged viewer is for orbiting a GLB; a guided room tour requires its own navigation design.
