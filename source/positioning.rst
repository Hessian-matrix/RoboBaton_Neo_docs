实时视图
========================

.. figure:: _static/manual/page-vioTab-annotated.png
   :alt: 实时视图分区：功能控制区启停定位，中央查看运动轨迹与相机图像，右侧查看位姿读数
   :target: _static/manual/page-vioTab-annotated.png
   :figclass: web-page-overview

   点击图片查看分区标注

.. web-tutorials:: positioning
   :title: 功能演示
   :no-intro:

.. container:: doc-next

   返回 :doc:`web-guide` 查找其他操作；接口字段与程序接入见 :doc:`api-reference`。

.. container:: product-footnote

   \* 截图与视频为演示数据。


监控与定位
----------------------------------------

设备监控 API 新增芯片温度查询，网页同步显示温度。网页还会显示浏览器实际收到的有效位姿帧率，收起位姿浮窗后仍可查看帧率。

优化 VIO 算法，提升设备旋转时的定位鲁棒性和精度。 优化VIO性能，在几乎匀速运动时效果更优。
