Firmware updates and restart
==============================

Firmware downloads
--------------------

The latest version is  V2.1.0（2026-12-01）。

* `Download latest firmware <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw>`_
* `Download  SHA256 Checksum file <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw.sha256>`_
* `V2.1.0 Release details <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases/tag/v2.1.0>`_ · `All releases <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases>`_

The firmware and checksum links always point to the latest release. For a specific version, open the release history.

V2.1.0
--------

* Grayscale MJPEG streaming and recording now support 60 fps. Streaming, browser recording and TF card recording offer 30 or 60 fps, with 30 fps as the default. If VIO has already started at 30 Hz, grayscale streams started afterwards are limited to 30 fps.

* Browser recordings can be downloaded as a single ZIP for the entire session or as individual volumes. Available data can still be exported when volumes are missing; the export is marked incomplete.

* Fixed an intermittent failure to download an entire recording containing grayscale images and IMU data.

* The device monitoring API now provides chip temperature, also displayed in the web interface. The page shows the rate of valid pose frames actually received by the browser, including when the pose window is collapsed.

* Improved the VIO algorithm for greater positioning robustness and accuracy during device rotation.

If an older web interface has no update-check option, download the package and upload it manually. Screenshots and videos below show an earlier version; use the controls shown on your current device.

After downloading, select ``RoboBaton-Neo.viofw``，on the device’s update page. Upload, wait for validation, install, then restart when prompted.
Confirm the version shown by the device and read the release notes. Keep power stable throughout installation.

.. figure:: _static/manual/page-updateTab-annotated.png
   :alt: Version and Status, Select Installer Package and Upload and Verify
   :target: _static/manual/page-updateTab-annotated.png
   :figclass: web-page-overview

   Select the image to view the controls

.. web-tutorials:: update
   :title: Feature walkthrough
   :no-intro:
   :compact:

.. container:: doc-next

   Back :doc:`web-guide` Find other operations; interface field and program access :doc:`api-reference`。

.. container:: product-footnote

   \* Screenshots and videos use demonstration data.

Update status and version identity
----------------------------------

GET /api/update no longer returns installed. running and gateway_running describe the actual
running programs, while package describes the candidate; never substitute one for the other.
After installation but before restart, the running identity still describes the old version.
A newly started version does not establish that operation has completed.
The page checks firmware/latest.json and downloads/uploads a package after user confirmation.
Installation and restart remain explicit actions. Reminders can be deferred for 24 hours per device/version.
