# Neo observations: units are part of the data

- USB is an IP connection. Use the origin explicitly supplied by the owner. `192.168.11.1` is the factory example, not discovery. A successful connection is not a valid VIO solution.
- HTTP uses a local right-handed world with Z up; initial heading is not north. `pose.position` is the IMU origin (m) and named `orientation.x,y,z,w` rotates IMU vectors into world. Velocity and angular rate are expressed in the IMU frame. Device motion is not necessarily motion of the camera centre or robot base.
- UART poses already incorporate mount and reference alignment. Their quaternion order is `w,x,y,z`. Respect `frame_id` and `child_frame_id`. Do not apply the HTTP transform blindly or apply a mount twice.
- Sensor timestamps use `CLOCK_MONOTONIC_RAW`, not UTC, network time, file creation time or array order. Keep seconds and nanoseconds as integers. Keep sequence numbers as decimal strings through JSON/JS. Treat `null` as unavailable, not identity, `(0,0,0)` or zero velocity. Split on source epochs, boot changes and time resets. Assess clock overlap before associating observations.
- IMU: acceleration in m/s², angular rate in rad/s. Check the saved sample rate (commonly 200 Hz). Never infer translation by uncorrected double integration. Bias, gravity, lever arm and time offset matter.

## Calibration and projection

Prefer the calibration snapshot from this recording. A live default is not evidence of saved calibration. The public DS model has `fx, fy, cx, cy, xi, alpha`. Its 544×640 calibration describes the VIO image, not necessarily the 1080×1280 color stream. Check crop, orientation, resize, optical centre and pixel-centre convention. Check reprojections before using a scaled intrinsic matrix. Do not treat DS coefficients as OpenCV distortion parameters. Given camera vector `(x,y,z)`, let `d1=norm(x,y,z)`, `z1=xi*d1+z`, `d2=norm(x,y,z1)`, `d=alpha*d2+(1-alpha)*z1`; within the projection domain `u=fx*x/d+cx`, `v=fy*y/d+cy`. `examples/sparse.py` resamples forward-facing rays, not the entire fisheye sphere.

`T_cam_imu` in the API maps IMU coordinates to camera coordinates, camera axes right/down/forward. `mono.conf` stores the inverse in `cam0_camera_T_BS_row_major`. For column vectors:

- `T_world_cam = T_world_imu @ inverse(T_cam_imu)`; the inverse translation is `-R.T @ t`.
- A COLMAP extrinsic is `T_cam_world = inverse(T_world_cam)`; its translation is not the camera centre. Text quaternions use `qw qx qy qz`.
- Associate `t_imu = t_camera + camera_imu_time_offset_s` once. Interpolate positions and unit quaternions only between valid nearby measurements in the same epoch.

Preserve the original convention and every basis/scale change. Blender is normally Z-up and looks along local −Z with +Y up; glTF is Y-up. Check a measured span, a visible landmark and left/right before trusting an export. Neo relative depth is not a measured metric range. Always label the evidence for scale.
