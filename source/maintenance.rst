在线更新与重启
========================

固件下载
--------

当前最新版本为 V2.2.6（2026-12-22）。

* `下载最新固件 <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw>`_
* `下载 SHA256 校验文件 <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw.sha256>`_
* `V2.2.6 版本详情 <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases/tag/v2.2.6>`_ · `全部历史版本 <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases>`_

最新固件及校验文件使用固定链接，后续版本发布后无需更换网址。需要指定版本时，从历史版本页面下载。

V2.2.6
--------

* 飞控接入页面新增 ArduPilot 和 PX4 外部导航融合反馈。连接及定位正常时保留最近一次确认结果，无法确认时提示到地面站核对。实时融合状态请以地面站为准。
* 修复将彩色图像录制到浏览器时实时预览黑屏的问题。支持 MJPEG、H.264 和 H.265，停止录制后自动恢复独立预览。

.. important::

   升级提醒：安装补偿格式从 2.2.4 起变更。若在更早版本设置过，且未在 2.2.4 或更高版本重新设置，请升级后重新配置并保存，下次启动 VIO 时生效。一直使用默认值则无需操作。

   具体操作见 :doc:`mount-settings`。

旧版网页若没有检查新版本的入口，请手动下载并上传更新包。下方截图和视频为较早版本演示，按钮名称与布局以当前设备为准。

下载后，在设备网页的更新页面选择 ``RoboBaton-Neo.viofw``，上传完成并通过检查后安装，按提示重启。
固件版本以设备识别的版本及发布说明为准；安装期间保持供电稳定。

.. figure:: _static/manual/page-updateTab-annotated.png
   :alt: 版本与状态、选择安装包与上传并校验
   :target: _static/manual/page-updateTab-annotated.png
   :figclass: web-page-overview

   点击图片查看分区标注

.. web-tutorials:: update
   :title: 功能演示
   :no-intro:
   :compact:

.. container:: doc-next

   返回 :doc:`web-guide` 查找其他操作；接口字段与程序接入见 :doc:`api-reference`。

.. container:: product-footnote

   \* 截图与视频为演示数据。

更新状态与版本识别
------------------

GET /api/update 已删除 installed，客户端不要继续依赖该字段。
running 和 gateway_running 表示实际运行程序版本，package 表示候选包，两者不得互相代填。
安装但未重启时运行版本仍为旧版；新程序启动不等于 operation 已完成。
网页通过固定 firmware/latest.json 查询新版，用户确认后下载并上传更新包。
安装和重启仍需用户操作；稍后提醒按设备和版本延迟 24 小时。
