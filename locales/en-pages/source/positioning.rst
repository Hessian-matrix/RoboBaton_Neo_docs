Live view
===========

.. figure:: _static/manual/page-vioTab-annotated.png
   :alt: Live View: positioning controls on the left, trajectory and camera images in the center, and pose readings on the right
   :target: _static/manual/page-vioTab-annotated.png
   :figclass: web-page-overview

   Select the image to view the controls

.. web-tutorials:: positioning
   :title: Feature walkthrough
   :no-intro:

Full-resolution photos
----------------------------------------

In Live View, choose a format for your 1080×1280 photo: JPEG, PNG, YUV (NV21), 8-bit grayscale or sensor RAW10. To compare JPEG and YUV from the same frame, download them together as a ZIP file.

You can take photos while streaming uncompressed grayscale at 30 fps. Photo downloads may take longer to reduce the risk of dropped grayscale frames.

If the preview stops
----------------------------------------

Check the message in Live View. If another client is using the preview, close it on that client. If a color stream is running above 5 fps, stop it or reduce its frame rate to 5 fps or less. The preview reconnects automatically once the conflict clears.

.. container:: doc-next

   See the :doc:`web-guide` for other tasks and the :doc:`api-reference` for programmatic access.

.. container:: product-footnote

   \* Screenshots and videos use demonstration data.


Monitoring and positioning
----------------------------------------

The device monitoring API now provides chip temperature, also displayed in the web interface. The page shows the rate of valid pose frames actually received by the browser, including when the pose window is collapsed.

Improved the VIO algorithm for greater positioning robustness and accuracy during device rotation. Improved VIO performance during near-constant-velocity motion.
