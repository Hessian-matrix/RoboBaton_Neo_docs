RoboBaton Neo AI Toolkit
=========================

.. container:: doc-lead

   Want AI to connect your Neo, organize a recording, or turn real footage into a 3D scene? Choose a skill and tell your assistant what you want to make.

.. list-table:: Choose a skill
   :header-rows: 1
   :widths: 30 70

   * - Skill
     - What it does
   * - :ref:`Neo Device <neo-device>`
     - Connect to the device, read sensors and write integration code.
   * - :ref:`Neo Data <neo-data>`
     - Inspect recordings, extract images and trajectories, and check data quality.
   * - :ref:`Neo Spatial <neo-spatial>`
     - Reconstruct scenes for realistic viewing or editable models.

The three skills work independently, not as required steps. :ref:`MCP <neo-mcp>` is optional.

.. raw:: html

   <p><a href="../ai/latest/robobaton-neo-ai.zip" download>Download the toolkit</a> · <a href="../ai/latest/robobaton-neo-ai.zip.sha256">SHA-256</a> · <a href="../ai/latest.json">Version manifest</a></p>

.. _neo-install:

Install and get started
-------------------------

**Recommended: send this page's URL to an AI assistant that can work on your computer, and ask:**

   Read this page and install RoboBaton Neo Skills on this computer. Check the installation and explain how to start. Do not connect to a device or upload data.

An ordinary chat page may not be able to install local files. Use an assistant with local file and command access. The base tools need Python 3.11+, not a GPU toolkit, Blender or MCP.

Open a new session after installation, **invoke the skill manually**, then provide your files or task. Each module below has a short example.

.. raw:: html

   <details class="computer-help" id="install-details"><summary>Manual installation and details (also for AI assistants)</summary>

1. Download the ZIP and separate checksum from this page. On Windows use ``Get-FileHash .\robobaton-neo-ai.zip -Algorithm SHA256``, on macOS ``shasum -a 256 robobaton-neo-ai.zip``, or on Linux ``sha256sum robobaton-neo-ai.zip``. Stop on mismatch.
2. Extract the entire folder to a permanent, real directory and read ``README.md``. Installed skills refer to it; do not copy only ``SKILL.md``. Do not use redirected skill parent directories.
3. Choose the actual host: ``claude``, ``codex`` or ``omp``. From the directory containing ``install.py``, check and preview before installing, then check again. For example, with OMP:

.. code-block:: console

   python install.py --host omp --check
   python install.py --host omp --dry-run
   python install.py --host omp
   python install.py --host omp --check

``--check`` reports ``missing`` or ``installed``. ``--dry-run`` previews paths without installing. A different skill with the same name blocks installation; do not overwrite it. To install only one skill, append e.g. ``--skill neo-data`` to each line. Use ``py -3.11`` on Windows or ``python3`` on macOS and Linux if needed.

**For the installing assistant:** verify the checksum, host, target directories and final installation. Do not also connect a device, upload recordings, install large dependencies, register MCP or run device tests. Explain any additional permissions needed rather than authorizing them yourself.

.. raw:: html

   </details>
   <details class="computer-help" id="neo-invoke"><summary>How do I invoke a skill in my assistant?</summary>

Select or type the skill entry, then describe your task. This table uses ``neo-data``; replace it with ``neo-device`` or ``neo-spatial`` as needed.

.. list-table:: Hosts and manual entry points
   :header-rows: 1
   :widths: 35 20 45

   * - Assistant
     - Install host
     - Manual entry
   * - Claude Code
     - ``claude``
     - ``/neo-data``
   * - OpenAI Codex
     - ``codex``
     - ``$neo-data``
   * - OMP
     - ``omp``
     - ``/skill:neo-data``

Ordinary chat does not need these skills. If another host cannot disable automatic invocation, keep them out of discovery paths and manually open ``skills/NAME/SKILL.md`` when needed. Codex and OMP share ``~/.agents/skills``; Claude Code uses ``~/.claude/skills``.

.. raw:: html

   </details>

.. _neo-device:

Neo Device · Connect and develop
-----------------------------------

Check device status and calibration, sample images, IMU and poses, or write integration code. You do not need a connected device to write code. Live reads need an approved address.

**Try it:** invoke ``neo-device``, then ask:

   Write a Python program to read three poses from Neo and explain the coordinate frames. Do not connect to the device yet.

.. raw:: html

   <details class="computer-help" id="device-details"><summary>Live reads, CLI commands and device permissions</summary>

These read-only commands do not start VIO or recording. Valid poses need initialized tracking. The example address does not authorize access.

.. code-block:: console

   python neo.py info http://192.168.11.1 --section version
   python neo.py info http://192.168.11.1
   python neo.py capture http://192.168.11.1 odometry --count 3

Image sampling needs ``-o NEW_DIR``. ``gray`` saves raw PGM, ``gray_jpeg`` saves JPEG and ``color`` retains the actual codec. ``capture.json`` preserves original headers and settings. Check ``ok``, ``received`` and ``timing``; reaching the requested count does not prove lossless delivery.

Full-resolution color above 5 fps may disconnect an existing preview. Check subscribers and available rates before acting on a resource conflict; do not terminate another user's session. Starting or stopping a recording needs explicit authorization. An accepted request is not a saved recording. Check status rather than blindly retrying an uncertain write.

See :doc:`sdk` and :doc:`sdk-python` for addresses, coordinate frames and client interfaces.

.. raw:: html

   </details>

.. _neo-data:

Neo Data · Recordings and trajectories
-----------------------------------------

Find out what a recording contains, whether volumes are missing or a capture stopped early. Export images, IMU and recorded poses with their original timing. Reuse an existing SDK export without unpacking it again.

**Try it:** invoke ``neo-data``, then ask:

   Inspect room.tar. Extract six color samples and any recorded trajectory. Tell me whether it is suitable for reconstruction and what needs recapturing.

.. raw:: html

   <details class="computer-help" id="data-details"><summary>Supported formats, CLI commands and results</summary>

Inputs include TF-card TAR/TAR.GZ, browser ZIP volumes, extracted directories, RBR segments and existing SDK exports. Standalone video and JPEG sequences also support inspection and preview. Supply all volumes of a browser session together, not a combined ZIP plus its constituent volumes.

.. code-block:: console

   python neo.py inspect room.tar
   python neo.py export room.tar -o run/export
   python neo.py preview run/export --channel color --count 6 -o run/frames
   python neo.py spatial run/export -o run/evidence

Use new output folders. Select ``gray`` for grayscale. MJPEG samples need no decoder. H.264/H.265 preview uses FFmpeg when available; some volumes require earlier data or a random-access frame. FFprobe is useful for standalone video. Missing sensor timestamps are not invented from playback rate.

* ``report.json`` and each ``recording.json`` identify structural checks, channels and exported files. Exit code 2 may leave a readable prefix; ``source_complete=null`` does not mean lossless. See :doc:`recording-tools`.
* Export an interrupted ``.rbr.part`` directly. Keep errors and ``valid_bytes``; do not append an end record or overwrite older exports.
* Sort volumes by recorded number, not renamed filenames. Preview samples across volumes without reserving slots for empty ones. ``written_count`` counts files written; ``count`` may include undecodable entries. A preview does not certify recording integrity.
* ``spatial.json`` preserves calibration, timing and recorded poses. ``totals.valid_poses`` includes observations from all volumes. Prefer source, stream and subscription identities in ``records.jsonl``: a legitimate stream restart is not a sequence-loss finding. Missing identities in standalone CSV stay unknown. Volumes and boundaries remain separate, not a globally optimized camera map.

.. raw:: html

   </details>

.. _neo-spatial:

Neo Spatial · Reconstruct and share
--------------------------------------

Turn real footage into a viewable 3D result: realistic rendering, editable geometry, or a presentation of an existing map or cloud. The assistant chooses a method based on coverage, hardware and your goal, not a fixed software stack.

**Try it:** invoke ``neo-spatial``, then ask:

   Reconstruct an editable room from room.tar that I can view in a browser. Compare several directions against the footage, check layout and details, and mark inferred areas.

Full-scene reconstruction uses independent agents for cross-review when the host supports them, followed by corrections and rechecking. Otherwise it uses clearly disclosed role-based review. Unseen surfaces are not measurements; a monocular model without independent scale evidence cannot establish dimensions.

.. raw:: html

   <details class="computer-help" id="spatial-details"><summary>Multi-view review, method choices and delivery checks</summary>

**Faithful where observed, explicit where uncertain.** For a full scene or high-fidelity task, the lead agent builds and integrates; independent subagents review spatial structure and visual detail. Findings must refer to source frames, viewpoints or objects, not agreement on a written summary. Compare different directions, normal eye level and important occlusions. Check doors, windows, glass versus walls, orientation, missing or duplicated objects, materials and scale relationships. Correct findings and review again. Simple cloud conversion or data inspection need not use multiple agents.

Reviewers have the same data permissions as the lead. Multiple agents do not authorize sending images to external models. Reproduce observed details where supported; label unclear or conflicting evidence instead of inventing surfaces. Without subagent support, use separate role-based passes and state that no independent agent review occurred.

Start from a recording, map, cloud or model. Consider Gaussian rendering for realistic views or tools such as Blender for editable assets. Check drift and revisits even with VIO. ``python neo.py runtime`` reports local capabilities; the base installation downloads no 3D tools or models automatically.

``knowledge/spatial.md`` provides open-ended routes and validation guidance; ``examples/indoor.md`` is one indoor case. ``examples/sparse.py`` is an optional Double Sphere rectification, sparse mapping and global bundle adjustment example. It requires extra dependencies and is not a finished scene generator.

For an uncompressed, self-contained GLB, build a local orbit viewer:

.. code-block:: console

   python neo.py view room.glb -o run/web
   python neo.py artifacts room.glb run/web/Open_Scene.html -o run/checks

Open ``Open_Scene.html`` in a modern WebGL 2 browser and exercise orbit, zoom and reset. File checks cannot replace visual review. The example viewer does not implement indoor walking or Gaussian rendering. The Applications lab tour also involved modeling, manual review and custom navigation.

.. raw:: html

   </details>

.. _neo-mcp:

Local MCP · Optional
--------------------

Give your assistant direct local tool access: inspect or export recordings, sample data and check background jobs. It is off by default. Skills and CLI commands work without it.

**Try it:** when you need direct tool access, ask:

   Enable Neo's local MCP only for this session and this project. Do not connect to a device yet.

.. raw:: html

   <details class="computer-help" id="mcp-details"><summary>Optional dependencies, configuration and permissions</summary>

With permission, install the optional dependency in a separate environment:

.. code-block:: console

   python -m venv .venv
   .venv/bin/python -m pip install -r mcp/requirements.txt

Use ``.venv\Scripts\python.exe`` on Windows. Replace all three absolute paths below for clients supporting ``mcpServers``. Other hosts use the same command and arguments in their configuration format. The installer does not change MCP settings.

.. code-block:: json

   {
     "mcpServers": {
       "robobaton-neo": {
         "command": "/absolute/toolkit/.venv/bin/python",
         "args": ["/absolute/toolkit/mcp/server.py", "--workspace", "/absolute/project"]
       }
     }
   }

Enable only in the session where needed. The server uses stdio, not a listening port. Choose an existing workspace containing trusted inputs. Collect background results before exiting; cancellation may leave partial files.

Device access is disabled by default. Live reads need ``--device`` and an approved origin. Recording changes also require ``--allow-recording``, ``confirm: true`` on the request and explicit human authorization.

.. raw:: html

   </details>

.. _neo-privacy:

Privacy and troubleshooting
---------------------------

Tools process files locally; your assistant may still use a cloud model. Check permissions before sharing images or locations, connecting devices or installing extra software.

.. raw:: html

   <details class="computer-help" id="troubleshooting-details"><summary>Updates, removal and common issues</summary>

* **Skill missing:** check the host and install paths, then open a new session. Different copies with the same name are not overwritten.
* **Moving, upgrading or removing:** back up and move out only the installed toolkit skill directories. Codex and OMP share a location. Update paths or remove any manually configured MCP entry.
* **No trajectory:** check for recorded odometry and non-null poses. Overlapping images may support visual mapping; IMU alone cannot reconstruct a room.
* **JPEG grayscale conflict:** check subscribers and compare ``fps`` with ``available_fps`` using ``info --section gray_jpeg``. With VIO running, 60 fps may be unavailable. Select 30 fps or raw gray only with permission; settings do not change automatically.
* **No TF card:** choose USB browser storage on the device page, stop and download the ZIP. Preflight ``untested`` is not a successful write test.
* **Dark first grayscale frame:** compare several samples from one subscription rather than reconnecting for each first frame. Keep the originals and timestamps.
* **Interrupted capture:** ``ok=false``, ``received`` and ``capture.json`` preserve the complete prefix and headers. Reconnect to a new folder. Failure before the first sample does not mean data was captured.
* **Lower received rate:** ``complete`` only confirms count. Inspect ``timing.observed_hz`` and ``sequence_discontinuities``. High-rate MJPEG may skip numbers; raw gray's subsampled sensor sequence is not a loss counter.
* **Incomplete combined download:** check ``volumes``, missing ranges and segment configuration in ``result.json``. A first volume may close before its first color image. Keep the warning even if later data decodes.

.. raw:: html

   </details>
