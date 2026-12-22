Data recording and management
===============================

You can watch the live preview while recording color video in the browser with MJPEG, H.264 or H.265. When you stop recording, the separate preview resumes automatically.

.. figure:: _static/manual/page-recordTab-annotated.png
   :alt: Filter source, storage status and recording list
   :target: _static/manual/page-recordTab-annotated.png
   :figclass: web-page-overview

   Select the image to view the controls

.. web-tutorials:: recording
   :title: Feature walkthrough
   :no-intro:
   :compact:

.. container:: doc-next

   Back :doc:`web-guide` Find other operations; interface field and program access :doc:`api-reference`。

.. container:: product-footnote

   \* Screenshots and videos use demonstration data.

Segments and automatic volumes
----------------------------------------

TF segments roll over at approximately 256 MiB or 10 minutes; H.264/H.265 waits up to 10 seconds
for a random-access frame. Browser recording no longer has a cumulative 256 MiB limit.
ZIP volumes roll over at approximately 256 MiB or 10 minutes; video grace limits are approximately
264 MiB or 10 minutes 2 seconds. Each volume has a separate recording ID and shares its session_id.
end_reason is volume_rollover or user_stop and is separate from completeness.
source_complete=null means unknown. See :doc:`recording-tools` for parsing, CSV and video exports.


Recording and session downloads
----------------------------------------

Grayscale MJPEG streaming and recording now support 60 fps. Streaming, browser recording and TF card recording offer 30 or 60 fps, with 30 fps as the default. If VIO has already started at 30 Hz, grayscale streams started afterwards are limited to 30 fps.

Browser recordings can be downloaded as a single ZIP for the entire session or as individual volumes. Available data can still be exported when volumes are missing; the export is marked incomplete.

Fixed an intermittent failure to download an entire recording containing grayscale images and IMU data.


Color recording with the physical button
------------------------------------------

The SW2 physical button now supports custom color recording. Use the current color output settings or configure MJPEG, H.264 or H.265 separately. Saving a button preset does not change the current stream.
