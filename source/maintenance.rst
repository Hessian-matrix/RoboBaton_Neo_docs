在线更新与重启
========================

固件下载
--------

当前最新版本为 V2.1.0（2026-12-01）。

* `下载最新固件 <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw>`_
* `下载 SHA256 校验文件 <https://hessian-matrix.github.io/RoboBaton_Neo_docs/firmware/latest/RoboBaton-Neo.viofw.sha256>`_
* `V2.1.0 版本详情 <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases/tag/v2.1.0>`_ · `全部历史版本 <https://github.com/Hessian-matrix/RoboBaton_Neo_docs/releases>`_

最新固件及校验文件使用固定链接，后续版本发布后无需更换网址。需要指定版本时，从历史版本页面下载。

V2.1.0
--------

* 灰度 MJPEG 推流和录制新增 60 fps 档位。推流、网页录制和 TF 卡录制均可选择 30 或 60 fps，默认 30 fps。若 VIO 已按 30 Hz 启动，随后开启的灰度流最高为 30 fps。

* 网页录制支持整次打包下载。每次录制可下载为一个 ZIP 包，也可按卷下载。缺卷时仍可导出已有数据，导出结果会标记为不完整。

* 修复灰度图像与 IMU 同时录制时，偶尔无法整次下载的问题。

* 设备监控 API 新增芯片温度查询，网页同步显示温度。网页还会显示浏览器实际收到的有效位姿帧率，收起位姿浮窗后仍可查看帧率。

* 优化 VIO 算法，提升设备旋转时的定位鲁棒性和精度。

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
