Firmware updates and restart
==============================

Firmware downloads
--------------------

The latest version is V2.3.0 (2026-12-25).

* `Download latest firmware <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw>`_
* `Download the SHA-256 checksum <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw.sha256>`_
* `V2.3.0 release details <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases/tag/v2.3.0>`_ · `All releases <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases>`_

The firmware and checksum links always point to the latest release. For a specific version, open the release history.

V2.3.0
--------

* Capture full-resolution photos (1080×1280) in Live View. Save JPEG, PNG, YUV (NV21), 8-bit grayscale or sensor RAW10. Get JPEG and YUV from the same frame in a ZIP file.
* Improved the layout on small screens, fixed overlapping header text and made the LED guide easier to read.
* Live View shows whether another client or a color stream above 5 fps is blocking preview. Preview reconnects automatically once the conflict clears.
* Take photos while streaming uncompressed grayscale at 30 fps. Downloads may be slower to reduce frame drops.
* Fixed missing depth timestamps when streaming depth alone or after closing other streams.

.. important::

   Upgrade note: The mounting compensation format changed in 2.2.4. If last configured before 2.2.4, set it again and save after upgrading. It takes effect on the next VIO start. No action is needed if you always used defaults.

   See :doc:`mount-settings` for the mounting controls.

If an older web interface has no update-check option, download the package and upload it manually. Screenshots and videos below show an earlier version; use the controls shown on your current device.

On the device’s update page, select and upload ``RoboBaton-Neo.viofw``. Once the file passes validation, install it and restart when prompted.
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
