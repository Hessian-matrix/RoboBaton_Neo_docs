数据录制与管理
========================

将彩色视频录制到浏览器时，使用 MJPEG、H.264 或 H.265 均可同时查看实时预览。停止录制后，页面会自动恢复独立预览。

.. figure:: _static/manual/page-recordTab-annotated.png
   :alt: 筛选来源、存储状态与录制列表
   :target: _static/manual/page-recordTab-annotated.png
   :figclass: web-page-overview

   点击图片查看分区标注

.. web-tutorials:: recording
   :title: 功能演示
   :no-intro:
   :compact:

.. container:: doc-next

   返回 :doc:`web-guide` 查找其他操作；接口字段与程序接入见 :doc:`api-reference`。

.. container:: product-footnote

   \* 截图与视频为演示数据。

分段与自动分卷
----------------------------------------

TF 段约 256 MiB 或 10 分钟切换，H.264/H.265 等待随机访问帧最多 10 秒。
浏览器录制取消累计 256 MiB 上限，按约 256 MiB 或 10 分钟分为多个 ZIP；
视频等待上限约为 264 MiB 或 10 分 2 秒。每卷独立编号，同一会话共享 session_id。
结束原因为 volume_rollover 或 user_stop，与完整性分开判断；source_complete=null 表示未知。
下载包解析、CSV 和视频导出见 :doc:`recording-tools`。


录制与整次下载
----------------------------------------

灰度 MJPEG 推流和录制新增 60 fps 档位。推流、网页录制和 TF 卡录制均可选择 30 或 60 fps，默认 30 fps。若 VIO 已按 30 Hz 启动，随后开启的灰度流最高为 30 fps。

网页录制支持整次打包下载。每次录制可下载为一个 ZIP 包，也可按卷下载。缺卷时仍可导出已有数据，导出结果会标记为不完整。

修复灰度图像与 IMU 同时录制时，偶尔无法整次下载的问题。


实体按键彩色录制
------------------------------------------

实体按键 SW2 支持自定义彩色录制。 可沿用当前彩色输出，也可单独设置 MJPEG、H.264 或 H.265；保存按键预设不会改变当前推流。
