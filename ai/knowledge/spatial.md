# Spatial choices for Neo

The goal determines the representation. These are composable options, not a required pipeline. Preserve a supplied map, model, pose solution or export if it already meets the brief. Ask about the desired result, not which optimizer to use. Keep processing local unless the owner approves otherwise. Check the license of each tool, weight and output for the intended distribution.

## Establish what can be known

- Time and sequence checks preserve source, stream and subscription identities. Prefer an export's `records.jsonl` metadata over a CSV that omits stream fields; a standalone CSV cannot recover those unknown identities. A legitimate stream restart is a boundary, not evidence of dropped samples. Do not merge trajectory segments across those boundaries.
- Start with the relevant fields in `knowledge/neo.md`. `python neo.py spatial EXPORTED -o RUN/evidence` writes an observation index and, when recorded poses are usable, an XY path. Read the summary first. `spatial.json` retains poses, breaks, camera, time ranges, missing files and limits. Check the named source for calibration. A default calibration or a valid CRC cannot establish accuracy. Inspect actual images across positions and times, not only the middle frame.
- With VIO: convert IMU to camera at the correct time, keep epochs separate, and project matched tracks before trusting the prior. Measure orientation, relative motion and scale residuals. A reset or poor initialization is not a loop. Propose revisits by visual similarity as well as time/distance. Verify geometrically with inliers spread across the image and multiple views. Downweight disagreeing priors; refine a pose graph and/or bundle-adjust cameras and landmarks jointly. Verify on independent tracks or revisits not used to fit the model. Report drift before and after where observable, otherwise explicitly say closure is unverified.
- Without poses: pick sharp, overlapping views with translation; pure rotation supports a panorama, not triangulation. Consider direct/learned pose estimation, a global solver or conventional SfM. For long sequences favor local neighbors plus retrieval and verified nonlocal edges, not all pairs. Keep tracks, image names and the exact warp. Reject weak components rather than joining them by eye. Without adequate visual overlap, use a reliable partial deliverable and specify which connecting pass to capture.
- Geometry: compare gravity with visible verticals and floor planes. Use an independently measured span if available. Scale from IMU needs excitation, time and lever-arm correction, gravity and bias estimates; verify consistency over multiple windows. A relative depth predictor may help fill surfaces; use any suitable method, align its units or inverse depths to valid multi-view observations, and gate by cross-view consistency. Do not convert predicted depth to metres by labeling it. Mask dynamic people and handle glass, screens and repeated furniture separately.

## Optional visual reference

`examples/sparse.py` uses NumPy, OpenCV and pycolmap 4.2.1 on CPU. In an isolated environment if needed, install `numpy opencv-python-headless pycolmap==4.2.1` only with permission. For one continuous SDK JPEG channel, a small pilot is:

```text
python examples/sparse.py RUN/export/recording-001 --channel gray --count 24 --stride 2 -o RUN/pilot
```

Choose sampling for motion, not for a particular frame rate. For color add `--channel color` instead of gray. If dimensions differ, first verify full-frame scaling in both axes (not a crop or rotation); only then add `--full-frame`. A scaled DS camera is an initial approximation: check corner residuals. Use `--skip` and `--count` to isolate one epoch. For Annex B, decode consecutive units from a verified random access point, preserve display-order timestamps and associations separately, and adapt the input reader rather than renaming the video. Never invent DS calibration for generic photos.

The example resamples a central pinhole view, matches small sets exhaustively or longer sets sequentially, triangulates and performs global bundle adjustment on the largest registered component. It does **not** fuse VIO, solve absolute scale or guarantee loop closure. `views.json` maps images back to records. `spatial.json` names the COLMAP model, relative scale and residuals. Inspect `points.ply`, registered fraction, parallax, track lengths, disconnected rooms and drift. Low residuals alone are not acceptance. Switch solvers, add verified revisit matches or adjust the projection when justified.

Retain the matching `images/` when handing a posed model to a trainer; `sparse/0` alone is not enough. For an editable handoff check camera centres as `-Rᵀ t` and convert the camera axes once. Compare actual forward/up vectors and frame markers on independent reopen. With a tight execution window, finish the smallest usable handoff first and preserve it before improving the presentation.

## Reality capture

For a photo-like tour choose a renderer/trainer compatible with the images, camera model, compute and target platform. Examples include Brush (WebGPU), gsplat-based tools or another supported local trainer. A GPU model alone is not a memory budget. Check free VRAM, driver compatibility, initial scene extent and storage. Start with bounded images and a limited point count when uncertain. Inspect short training runs for double walls, misplaced cameras and texture floaters before increasing resolution, detail or steps. Don't train on contradictory poses. Mesh reconstruction or a calibrated panorama can be preferable when the hardware or motion is unsuitable.

A typical input is `images/` plus `sparse/0/{cameras,images,points3D}.bin`. Use only registered images with matching filenames and the correct projection. Check the selected trainer's current help; see `examples/indoor.md` for one prior configuration. A splat PLY is not a mesh or the `points.ply` of sparse features. Verify the output property layout and basis in a Gaussian-aware viewer, evaluate unseen views and camera motion, and retain the uncompressed model when testing compact exports.

## Editable scene and interactive delivery

Use recovered planes, points, calibrated views, observed object dimensions and feedback to construct a plan. Record source frame IDs or label inference per item. Model architectural openings and circulation before furniture. Add details as separate named parts; check front/back, repeated items, contact points and scale. Use Blender, Sculta or another suitable tool. A minimal **synthetic** plan demonstrates the editable path without a recording:

```text
blender --background --factory-startup --python-exit-code 1 --python examples/build_scene.py -- examples/plan.json RUN/asset
python neo.py view RUN/asset/scene.glb -o RUN/web
python neo.py artifacts RUN/asset/scene.blend RUN/asset/scene.glb RUN/web/Open_Scene.html -o RUN/checks
```

Use a new folder each time. The plan uses Z-up metres, centre positions, full dimensions, optional `yaw_deg`, boxes or cylinders and a hex palette. Review or replace the example with real evidence; it is not a trained scene generator. Object evidence stays in the Blender file, not exported extras. Reopen the project independently. For the self-contained viewer, export uncompressed glTF 2.0 binary with embedded textures; use a modern browser with WebGL 2 and import maps. Check orbit, zoom, reset and actual pixels while offline. A room walk-through needs added viewpoints, motion and collision validation beyond orbit controls. For public assets review logos, text, faces, metadata, filenames and network requests. Only publish with approval; never include raw logs or source imagery by default.

## Multi-agent, multi-view acceptance

For full-scene or high-fidelity reconstruction, follow the mandatory cross-review rule in `skills/neo-spatial/SKILL.md` when the host supports subagents. Give the structure reviewer and detail reviewer separate assignments and read-only access to the permitted evidence and current asset. They should inspect references themselves before relying on the author's interpretation. Review can run in parallel; scene edits and shared device access remain owned by the lead.

Select comparison views that exercise different sides and meaningful uncertainties: entrance and exit, opposite wall, normal eye level, furniture backs, glazing, blind positions, fine markings and occlusions. Reuse recorded views to test alignment; label separate views held out of fitting if making a generalization claim. A high view count from one direction is not coverage. When input or rendering access is limited, state the missing checks rather than passing a scene from text alone.

A useful finding identifies the object or view, source frame/time or other evidence, the discrepancy, whether the surface was observed or inferred, and the correction or unresolved reason. Confirm defects against the original, correct them, then ask the relevant reviewer to recheck the affected views. Preserve valid disagreements and uncertain geometry in the handoff; do not manufacture hidden surfaces. Use the final viewer/project to verify navigation and camera orientation after geometry changes.

All agents share the owner's privacy and transfer permissions. A local file path does not make an external vision model local. Without subagent support, use clearly separated structure/detail passes yourself and name the limitation. Keep small inspection or conversion tasks small; this review contract does not prescribe a solver, software stack or a universal modeling pipeline.
