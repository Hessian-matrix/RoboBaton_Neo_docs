ROS 1 integration
=======================

The SDK provides a host-side ROS 1 package for HTTP odometry, grayscale JPEG, IMU
and camera parameters. No firmware change is required.

Prepare and build
-----------------

Download the SDK and extract it to /absolute/path/neo-sdk. Connect Neo, start VIO
in the device web interface and wait for initialization. Load your ROS environment
and use the same Python interpreter that runs the node. Replace example paths with
your own workspace paths. ROS 1 requires Python 3 (for example Noetic); ROS 2 requires
rclpy and colcon in the active environment.

Build and start the node:

.. code-block:: bash

   python3 -m pip install -e /absolute/path/neo-sdk/SDK/python
   mkdir -p /your/catkin_ws/src
   ln -s /absolute/path/neo-sdk/SDK/ros/ros1/robobaton_neo /your/catkin_ws/src/robobaton_neo
   cd /your/catkin_ws
   catkin_make
   source devel/setup.bash
   roscore

In another terminal with the same environment:

.. code-block:: bash

   source /your/catkin_ws/devel/setup.bash
   rosrun robobaton_neo neo_odometry.py _origin:=http://192.168.11.1

In another terminal with the same environment:

.. code-block:: bash

   rostopic echo -n 1 /neo/odometry
   rostopic echo -n 1 /neo/source_header
   rostopic hz /neo/odometry
   rostopic hz /neo/image/compressed
   rostopic echo /neo/image/source_header

Check the new sensor topics:

.. code-block:: bash

   rostopic hz /neo/imu
   rostopic echo /neo/camera_info
   rostopic echo /neo/imu/source_header

For multiple computers, check ROS_MASTER_URI and host reachability (ROS 1), or
ROS_DOMAIN_ID and DDS discovery (ROS 2). A ROS distribution compatibility matrix
has not been validated.

Full node source
----------------

.. literalinclude:: _sdk/SDK/ros/ros1/robobaton_neo/scripts/neo_odometry.py
   :language: python

Published topics
----------------

* /neo/odometry: nav_msgs/Odometry, valid pose and IMU-frame velocity.
* /neo/image/compressed: sensor_msgs/CompressedImage, 544 x 640 grayscale JPEG.
* /neo/imu: sensor_msgs/Imu, acceleration in m/s² and angular velocity in rad/s.
* /neo/camera_info: sensor_msgs/CameraInfo, matching image stamp and optical frame.
* /neo/calibration: std_msgs/String, full calibration JSON with model, extrinsics, time offset, noise parameters and source.
* /neo/source_header, /neo/image/source_header, /neo/imu/source_header: std_msgs/String, original device seq/stamp JSON.

JPEG bytes are forwarded without decoding or re-encoding. The format is
mono8; jpeg compressed mono8. OpenCV and cv_bridge are not required.
Use compressed transport on /neo/image, or subscribe directly to /neo/image/compressed
as CompressedImage. Raw Image and TF are not published.

IMU axes retain the device convention. Orientation is unavailable
(orientation_covariance[0]=-1). Other covariance entries are zero, meaning unknown,
not zero noise.

Camera parameters
-----------------

CameraInfo uses the custom distortion_model=double_sphere, D=[xi, alpha],
K containing fx/fy/cx/cy, identity R and zero P (no rectified projection).
ROS 1 uses D/K/R/P; ROS 2 uses d/k/r/p. This is neither plumb_bob nor equidistant.
Generic image_proc and image_geometry consumers are not guaranteed to support it;
consumers must explicitly support Double Sphere.

K is populated only for source=saved. With source=default, zero K indicates an
uncalibrated camera; nominal parameters remain in /neo/calibration. Parameters
apply only to 544 x 640 grayscale images. A resolution mismatch is rejected.
These are not parameters for full-resolution color images.

Calibration is read once at startup and frozen for the session. Read failure
prevents startup. Restart the node after changing device calibration.
ROS 1 latches /neo/calibration; ROS 2 republishes it with each image.
The node does not publish extrinsic TF or reapply camera_imu_time_offset_s.

Timestamps and coordinates
--------------------------

All sensors share one time anchor:

.. code-block:: text

   ROS header.stamp = host ROS time at node startup + device-relative timestamp

The host anchor is captured once at startup. Integer nanosecond addition preserves
source intervals without subtracting the first device sample or using receive/publication
time. CameraInfo has exactly the same stamp and frame as its corresponding image.
Original device timestamps are available on the source_header topics; separate topics
are not an atomic pair.

This mapping is not the actual capture time in UTC and does not compensate latency
or clock drift. If device time is measured since boot, the result includes that uptime
and may be ahead of the current host time. Account for this convention in cross-device
fusion and TF queries. Restarting the node creates a new anchor. Use the host ROS clock
for physical devices, not an inactive simulated /clock.

The default frames are neo_world and neo_imu. World Z points up; initial heading is not
geographic north. Velocity is expressed in the IMU frame; quaternion order is x/y/z/w.
The default image_frame is neo_camera_optical: X right, Y down, Z forward. Renaming
frames does not apply mounting compensation or an extrinsic transform.

Odometry assumed_pose_variance and assumed_twist_variance both default to 1000000
on the 6 x 6 diagonal. These are example assumptions, not device quality estimates.
Units are m²/rad² for position/angle and (m/s)²/(rad/s)² for linear/angular velocity.
Validate and adjust them before fusion. Null pose, twist or stamp values are skipped.

Queues and validation
---------------------

Images and odometry each retain only the latest sample; slow consumers may lose frames.
IMU uses a FIFO of up to 1000 samples and publishes each in order. Queue overflow,
IMU sequence gaps, sequence/time reversal or stream termination cause an error and exit.
There is no automatic reconnection across sessions. ROS/DDS subscribers may still drop
messages under overload or their own delivery policies; end-to-end losslessness is not guaranteed.

Both packages expose origin, image_frame, world_frame, imu_frame,
assumed_pose_variance and assumed_twist_variance. If global pip installation is disabled,
use the original ROS Python environment with:

.. code-block:: bash

   export PYTHONPATH=/absolute/path/neo-sdk/SDK/python:$PYTHONPATH
   python3 /absolute/path/neo-sdk/SDK/tests/test_ros_sensors.py -v

Host tests cover conversion, the fixed timestamp anchor, calibration HTTP, queues
and error handling. **Actual ROS builds/runtime, DDS transport and device connections
have not been validated.** Check topics, rates and axes after installation; disconnecting
the device must stop publication of stale data.
