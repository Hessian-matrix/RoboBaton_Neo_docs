---
name: neo-device
description: "Manual RoboBaton Neo device access and SDK integration. Use only when the user explicitly invokes neo-device."
disable-model-invocation: true
hide: true
---

# Neo Device

Only on an explicit user invocation. Respond in their language. Toolkit root: `../../` relative to this SKILL.md unless an absolute path is shown. Use the root's `neo.py` by absolute path; resolve inputs and outputs in the user's project, not the toolkit.

**Start with the requested outcome.** A code example needs no hardware. If asked to use a board, use only its user-specified or already configured origin. Don't discover hosts. Separate observed device data from examples. Prefer existing bindings, the bundled public SDK or an explicitly enabled `robobaton-neo` MCP; no MCP installation is required. Choose the least intrusive working route. Ask at most one outcome question when context cannot resolve it.

Read `knowledge/neo.md` for units, timing, transforms and provenance. Read `knowledge/device.md` for stream and recording semantics. Consult the matching SDK snapshot rather than guessing an endpoint. Only load relevant sections.

## Useful actions, not a fixed sequence

- To inspect: `python neo.py info http://192.168.11.1` or add `--section version`, `calibration`, `recording`, `gray`, `gray_jpeg` or `color`. This is an example USB address, not permission to contact it. Check actual configuration before capture. Color above 5 fps can disconnect an existing preview; avoid interrupting other work.
- For a bounded sample use `python neo.py capture ORIGIN imu --count 3`, `odometry`, or `gray`/`gray_jpeg`/`color` with `-o NEW_FOLDER`. Do not insert full image payloads or long streams in the conversation. Preserve timestamps and missing samples. Check requested vs received, `valid_poses` and frame size. Confirm before sharing even sample frames with an external model.
- For recording: `python neo.py record ORIGIN status` or `check --channels gray imu`. A status read does not initiate a preflight. For authorized changes read the device notes first. Acknowledgement is not recording success. Never start VIO, alter presets, reboot, or retry an uncertain write as a new request.
- For a developer, tailor a runnable local program to their language and sensor channels. Avoid hard-coded local paths. See `examples/read_pose.py` for a bounded read. For ROS, C++ and UART, consult the corresponding official SDK guide or the user's installed version. State the coordinate frame at each boundary and include shutdown, timeout and discontinuity handling.
- Use a user-supplied path or environment variable to locate a separate toolkit in generated examples; do not depend on the development machine's directory layout. Report what actually ran. For a dark first image, compare later frames from the same subscription before diagnosing failure. Never silently discard requested samples.
- For a failed stream, inspect the retained samples and `capture.json`. `received` is the completed prefix, not the requested count. Keep the original headers and error, and reconnect to a new output folder; do not overwrite the prefix or treat it as complete.

Use explicit consent for device changes, new software, external transfer, spending or publication. The invocation alone does not grant these. Report what the device actually returned, what was tested on a host only, and any remaining hardware verification, with paths to the results. For an archive-only task use the recording helpers directly rather than opening a device.
