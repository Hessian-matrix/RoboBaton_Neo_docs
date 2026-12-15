# Reading Neo recordings

Use the same public RBR1 client as the SDK download. Use an existing SDK export directly when offered. For TF TAR/TAR.GZ, browser ZIP, extracted segments or single `.rbr`/`.rbr.part`, inspect without extracting archives. Supply related ZIP volumes together in session order, not just the final one. Avoid mixing separate sessions.

```text
python neo.py inspect capture.tar
python neo.py inspect volume-001.zip volume-002.zip
python neo.py export capture.tar -o run/export
python neo.py preview run/export --channel color --count 6 -o run/frames
python neo.py spatial run/export -o run/map
```

The bundled SDK retains `report.json`, per-recording `records.jsonl`, `imu.csv`, `odometry.csv`, image payloads and configuration/calibration snapshots if present. `recording.json` indexes the export. Use fresh destinations. Never delete a prior export to retry; choose another folder. If a run fails report its path and whether a valid prefix was retained.

If exporting a previous SDK export, `recording.json` is only a reference to the original directory. Pass the original export to `preview` or `spatial`. For the optional MCP, `neo_recording_preview` with `channel=trajectory` on an export or odometry CSV writes the full evidence locally and returns paths and counts.

For an interrupted capture `python neo.py export 000001.rbr.part -o run/salvage` can exit 2 and still preserve all CRC-checked observations before a damaged record. Use that same export for preview and trajectory analysis. The first invalid or unverified byte is the zero-based `valid_bytes` offset, not necessarily the exact byte that failed. An end record is evidence from the writer; do not synthesize it. Do not replace a missing calibration with a live board's settings.

- Raw recording directories are checked for redirected descendants before passing them to the public SDK. Symlinks and Windows junctions are rejected rather than importing outside recordings. Copy approved inputs to a real directory; do not rely on a workspace-root check alone.
- CRC checks cover supplied records, not missing observations. `structurally_closed`, `declared_complete` and `source_complete` are independent; null source completeness stays unknown. A single segment cannot establish session completeness. Check nonconsecutive volumes, end reason, `terminal_volume_present`, missing calibration, `issue_counts`, `session_warnings` and per-segment valid bytes. The SDK caps issue details; use totals too. A rollover alone is not a user stop.
- For a browser **whole-session** ZIP, inspect `result.volumes`, `missing_volume_ranges`, `final_volume_unconfirmed` and segment-specific configurations. The manifest's color field can be null while a later segment contains real video. A mixed-channel first volume can end before color arrives. Distinguish a declared incomplete volume from CRC damage or proven data loss; preserve warnings even when all later frames decode. Never pass both the combined ZIP and its constituent volumes as one input set.
- Look at the actual `counts` for gray, color, IMU and odometry. A channel in the config does not imply data exists. Respect `source_epoch`, `stream_epoch` and subscription boundaries. Per-channel time order, sequence and timestamp gaps matter, not just the average frame rate. CSV `data_json` retains original fields; header seconds/nanoseconds describe the sample. `knowledge/neo.md` contains the frame contract.
- Gray and MJPEG can be sampled directly. H.264/H.265 output includes Annex B streams split by segment and epoch. Keep `stream_offset`, `stream_bytes`, random-access flags and PTS. Decoding may need the preceding volume or an independently decodable frame; don't infer missing P-frames, merge incompatible streams or replace sensor time with playback FPS. Stream integrity does not prove successful decoding. Use a trusted local decoder only as needed.
- Preview chooses positions across the ordered inputs, not equal quotas per volume. JPEG and independently decodable video units are preferred. An empty first volume can still produce a warning even if all requested samples come from later volumes. `count` includes diagnostic rows, `written_count` counts files written, not independently verified decodes. If no random access point exists, metadata can still be useful. Inspect `report.json` for integrity, not `preview.json`.
- For generic video or photo sets, distinguish inferred order, container time and absent metadata. If there is no camera or IMU information, do not synthesize Neo measurements. Use the actual codec and available metadata to choose how to extract images. Check for blur, parallax, dynamic subjects, changes of exposure, repeated texture, overlap and true revisits across the full sequence. Show representative evidence rather than thousands of rows. Suggest specific retakes for weak areas.
