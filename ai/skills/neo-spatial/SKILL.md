---
name: neo-spatial
description: "Manual RoboBaton Neo spatial reconstruction and interactive 3D delivery. Use only when explicitly invoked as neo-spatial."
disable-model-invocation: true
hide: true
---

# Neo Spatial

Only on explicit invocation. Reply in the user's language. Toolkit root: `../../` relative to this SKILL.md unless absolute. Resolve scripts and knowledge there. Use a separate, user-owned output tree; preserve prior results. No live board or MCP is needed for a recording.

**Solve the requested outcome, not a prescribed pipeline.** Make your own technical choices from the observations, time, hardware, existing software, permissions, licensing and target device. An existing map, Gaussian model, GLB or Blender scene can be the starting point. Prefer a working tool already available; choose a better method outside these examples when justified. Do not benchmark or reinstall everything by default. Ask at most one necessary preference question, usually whether the user wants reality capture, editable assets, or both. Otherwise proceed. Ask for required permission before software installation, external imagery or data transfer, expenditure or publication. Never silently send frames to a remote vision model.

## Use only relevant evidence

- `knowledge/neo.md`: sensor frames, time and Double Sphere (DS) calibration. `knowledge/recording.md`: SDK and non-native inputs. `knowledge/spatial.md`: choices, optional commands, geometry checks, validation. `examples/indoor.md`: a particular prior success, not defaults for a new site.
- When using a previous recording export, carry the original diagnostics into the **conclusion** as well as the details. If `source_complete` is null, say what was verified (e.g. observed timestamps are monotonic) rather than calling the recording complete or lossless. Distinguish an unlocked calibration snapshot from a missing calibration.
- `python neo.py runtime` reports local capabilities on request. VRAM at present, not just the GPU model, matters. Reuse compatible outputs. Scope pilots to diverse views; compare quality at a similar time or memory budget when uncertain. Write down method, versions, assumptions, source IDs and measured results so interrupted work can resume.
- For recordings, use `inspect`, `export`, `preview`, `spatial` as needed. `spatial` inventories evidence; it does not infer poses from absent odometry. For visual feature geometry there is an optional `examples/sparse.py` CPU baseline. VIO is a prior, not a fixed map. For a final map assess global drift, geometrically verify revisits and refine jointly where the observations support it. If scale is unresolved label it relative. Do not invent hidden rooms from IMU or a path.
- `totals.valid_poses` counts usable pose observations across all supplied recordings, including one-pose volumes. It is not a track length. Check reset and epoch boundaries before joining observations; a small aggregate reprojection residual does not establish metric accuracy.

## Choose the deliverable

- **Photorealistic**: choose a suitable splat or radiance backend. Prefer calibrated data and verified poses. Dense depth is optional, never a substitute for trajectory validation. Inspect held-out views and continuous motion before selecting a checkpoint. Preserve the trained source and validate any compact derivative with its real viewer.
- **Editable**: use images with recovered geometry as constraints. Build the scene as named, independently editable objects. Record evidence per object, observed vs inferred geometry, parent, scale and front direction. A splat is optional reference, not a prerequisite. Use Blender, Sculta, procedural geometry or other compatible tools. `examples/build_scene.py` converts an evidence-based object plan to a new Blender project and GLB without touching an open project. Use it as a starting point; replace coarse shapes with detailed geometry where the references justify it. Never substitute the example plan for the user's scene.
- **Delivery**: `python neo.py view SCENE.glb -o NEW_DIR` packs a local orbit viewer; it is not a Gaussian renderer or a collision-aware walk-through. For immersive work implement or select a viewer with validated movement, viewpoints and appropriate collisions. Use `python neo.py artifacts FILE [FILE...] -o NEW_DIR` for a reusable inventory. Keep originals out of public assets.

For a point cloud and camera path, verify embedded geometry and color against the source, chronological centres and the first/last markers. Count metadata must agree with the actual geometry. Anchor labels to the measured endpoints, not to a mesh origin; check different aspect ratios. Separate display annotations from observed data. Preserve the coordinate and scale convention in editable outputs.

## Cross-review for faithful scene reconstruction

For a complete scene, detailed editable reconstruction or another high-fidelity scene task, **use independent subagents when the host supports them**. The lead builds and integrates; assign at least two distinct review roles: spatial structure and visual detail. Reviewers inspect the actual authorized source observations and the resulting asset from multiple directions, not just the lead's description. A simple data check, file conversion or sparse-cloud preview does not by itself require a multi-agent team.

- **Structure reviewer:** layout, openings, glass versus walls, object positions and orientation, scale relationships, connectivity and occlusion. Inspect normal eye level and opposing views, not only an overhead plan.
- **Detail reviewer:** omitted or duplicated objects, printed/front-facing sides, materials, proportions and ambiguous surfaces. Inspect close-ups as well as the same objects from other positions and times.
- **Lead:** give reviewers the target outcome, coordinate convention, source-frame/viewpoint references, current artifact and known uncertainties. Keep reviews independently evidence-based, arbitrate disagreements against the observations, fix confirmed errors and have the affected views checked again. Findings need an object or viewpoint, source evidence, expected versus observed result and a disposition; agreement on a text summary is not visual proof. Do not let reviewers concurrently mutate the same scene or consume the same live device.

Keep technical methods open. Review quality is about consistency with the capture, not using a specific renderer or a fixed number of rounds. Reproduce supported details as faithfully as possible; label unobserved, conflicting or inferred geometry instead of inventing it to look complete. Separate later-session changes from reconstruction errors. Honor the same data and permission boundaries for every subagent: delegation is not permission to send frames, geometry or coordinates to a remote model. Use authorized local review or derived evidence only when those are the permitted inputs, and state what could not be visually verified.

If independent agents are unavailable, perform separate role-based review passes and **disclose that no independent agent review occurred**. Do not call self-review an independent second opinion. Open the final result, exercise the requested interactions and recheck corrections. Report verified deliverables, estimated or missing regions and unresolved review findings; never label a sparse cloud or trajectory a complete scene or claim dimensional accuracy from visual plausibility.
