Firmware updates and restart
==============================

Firmware downloads
--------------------

The latest version is V2.2.4 (2026-12-15).

* `Download latest firmware <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw>`_
* `Download the SHA-256 checksum <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw.sha256>`_
* `V2.2.4 release details <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases/tag/v2.2.4>`_ · `All releases <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases>`_

The firmware and checksum links always point to the latest release. For a specific version, open the release history.

V2.2.4
--------

* Before a firmware update, the web page lists tasks blocking the update, such as VIO, recording, data subscriptions and file downloads, and explains what to do.
* Fixed angle jumps when saving mounting settings near ±90° pitch. Changing the mounting position now preserves the original angles.
* Reduced angle jumps in the live orientation display and 3D mounting preview.
* Improved VIO positioning accuracy and robustness during sharp turns, impacts and rebounds.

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
