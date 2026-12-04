Live view
===========

.. figure:: _static/manual/page-vioTab-annotated.png
   :alt: Real-time view partition: functional control area is suspended, movement tracks and camera images are viewed centrally, position readings are viewed on the right
   :target: _static/manual/page-vioTab-annotated.png
   :figclass: web-page-overview

   Select the image to view the controls

.. web-tutorials:: positioning
   :title: Feature walkthrough
   :no-intro:

.. container:: doc-next

   Back :doc:`web-guide` Find other operations; interface field and program access :doc:`api-reference`。

.. container:: product-footnote

   \* Screenshots and videos use demonstration data.


Monitoring and positioning
----------------------------------------

The device monitoring API now provides chip temperature, also displayed in the web interface. The page shows the rate of valid pose frames actually received by the browser, including when the pose window is collapsed.

Improved the VIO algorithm for greater positioning robustness and accuracy during device rotation. Improved VIO performance during near-constant-velocity motion.
