RoboBaton Neo AI Toolkit
=========================

.. container:: doc-lead

   想让 AI 帮你连接 Neo、整理录制数据，或把实拍场景变成三维模型？选择一个技能，告诉助手你的目标即可。

.. list-table:: 选择你需要的技能
   :header-rows: 1
   :widths: 30 70

   * - 技能
     - 能做什么
   * - :ref:`Neo Device <neo-device>`
     - 连接设备、读取传感器，辅助编写接入程序。
   * - :ref:`Neo Data <neo-data>`
     - 解析录制包、提取图像与轨迹，检查数据质量。
   * - :ref:`Neo Spatial <neo-spatial>`
     - 根据实拍重建场景，制作写实浏览或可编辑模型。

三个技能可独立使用，不必按顺序调用。:ref:`MCP <neo-mcp>` 是可选工具，不是使用前提。

.. raw:: html

   <p><a href="../ai/latest/robobaton-neo-ai.zip" download>下载工具包</a> · <a href="../ai/latest/robobaton-neo-ai.zip.sha256">SHA-256</a> · <a href="../ai/latest.json">版本清单</a></p>

.. _neo-install:

第一次安装与使用
----------------

**推荐：把本页链接直接发给能操作本机的 AI 助手，并告诉它：**

   请阅读这个页面，帮我在当前电脑安装 RoboBaton Neo Skills。检查安装结果，并告诉我如何开始使用。不要连接设备或上传数据。

普通聊天网页未必能安装本机文件；需要具备文件和命令执行能力的助手。基础工具需要 Python 3.11+，不必先装 GPU 工具、Blender 或 MCP。

安装后新开会话，**手动选择所需技能**，再提供文件路径或任务。下面每个模块都有一句使用示例。

.. raw:: html

   <details class="computer-help" id="install-details"><summary>手动安装与详细说明（也供 AI 助手读取）</summary>

1. 从本页下载 ZIP 与独立校验文件。Windows 用 ``Get-FileHash .\robobaton-neo-ai.zip -Algorithm SHA256``，macOS 用 ``shasum -a 256 robobaton-neo-ai.zip``，Linux 用 ``sha256sum robobaton-neo-ai.zip``。摘要不一致时停止。
2. 完整解压到长期保留的真实目录，阅读 ``README.md``。技能会引用此目录，不要只复制 ``SKILL.md``。不要使用重定向的技能父目录。
3. 根据实际宿主选择 ``claude``、``codex`` 或 ``omp``，在含 ``install.py`` 的目录先检查与预览，再安装、复查。下面以 OMP 为例：

.. code-block:: console

   python install.py --host omp --check
   python install.py --host omp --dry-run
   python install.py --host omp
   python install.py --host omp --check

``--check`` 显示 ``missing`` 或 ``installed``；``--dry-run`` 只列出计划目录，不写入技能。不同内容的同名技能会阻止安装，不能直接覆盖。只装一个技能时，每行追加例如 ``--skill neo-data``。Windows 可用 ``py -3.11``，macOS / Linux 可用 ``python3``。

**给安装助手的边界：** 核对校验值、宿主、目标目录及安装结果；不要顺便连接设备、上传录制、安装重型依赖、注册 MCP 或运行设备测试。需要额外权限时单独说明，不替用户授权。

.. raw:: html

   </details>
   <details class="computer-help" id="neo-invoke"><summary>不同 AI 助手如何手动调用？</summary>

在输入框手动选择或输入技能入口，再跟上任务。下面以 ``neo-data`` 为例；可替换为 ``neo-device`` 或 ``neo-spatial``。

.. list-table:: 宿主与手动入口
   :header-rows: 1
   :widths: 35 20 45

   * - AI 助手
     - 安装宿主名
     - 手动入口
   * - Claude Code
     - ``claude``
     - ``/neo-data``
   * - OpenAI Codex
     - ``codex``
     - ``$neo-data``
   * - OMP
     - ``omp``
     - ``/skill:neo-data``

普通聊天无需加载这些技能。其他宿主若不能关闭自动调用，不要放入自动发现目录；需要时手动让助手读取 ``skills/技能名/SKILL.md``。Codex 与 OMP 共用 ``~/.agents/skills``，Claude Code 使用 ``~/.claude/skills``。

.. raw:: html

   </details>

.. _neo-device:

Neo Device · 设备与开发
--------------------------

查询设备状态与标定，读取图像、IMU 和位姿，或让助手编写接入程序。只写代码时不必连接设备；真实读取需要指定获准的地址。

**这样使用：** 手动调用 ``neo-device``，然后说：

   帮我写一个 Python 程序，读取 Neo 的三条位姿并说明坐标系。先不要连接设备。

.. raw:: html

   <details class="computer-help" id="device-details"><summary>实际读取、命令行与设备操作边界</summary>

以下只读命令不启动 VIO 或录制。有效位姿要求设备已完成定位初始化；示例地址不是访问授权。

.. code-block:: console

   python neo.py info http://192.168.11.1 --section version
   python neo.py info http://192.168.11.1
   python neo.py capture http://192.168.11.1 odometry --count 3

图像采样需指定 ``-o 新目录``。``gray`` 保存原灰 PGM，``gray_jpeg`` 保存 JPEG，``color`` 保留实际编码；``capture.json`` 记录原始时间头及配置。检查 ``ok``、``received`` 和 ``timing``，不要把收够样本当成无丢帧。

全彩超过 5 fps 可能断开已有独立预览。遇到资源冲突，先查占用与可用档位，不强行终止他人的会话。录制启停需要明确授权；请求已接收不等于录制成功，响应不明时先查询状态，不盲目重复。

设备地址、坐标及开发接口见 :doc:`sdk` 和 :doc:`sdk-python`。

.. raw:: html

   </details>

.. _neo-data:

Neo Data · 录制与轨迹
------------------------

检查录制包里有什么、是否缺卷或中断，导出图像、IMU 和已有位姿，保留原始时间依据。已有 SDK 导出可直接复用，不必重复解包。

**这样使用：** 手动调用 ``neo-data``，然后说：

   检查 room.tar，抽取六张彩色图和可用轨迹，告诉我数据是否适合重建、哪些地方需要补拍。

.. raw:: html

   <details class="computer-help" id="data-details"><summary>支持的格式、命令行与结果说明</summary>

支持 TF 卡 TAR/TAR.GZ、浏览器 ZIP 分卷、解包目录、RBR 段和原有 SDK 导出；普通视频与 JPEG 序列也可检查、预览。同一浏览器会话的所有卷一起提供，不要把整次 ZIP 和对应分卷重复传入。

.. code-block:: console

   python neo.py inspect room.tar
   python neo.py export room.tar -o run/export
   python neo.py preview run/export --channel color --count 6 -o run/frames
   python neo.py spatial run/export -o run/evidence

每个输出目录必须是新的。灰度图选 ``gray``。MJPEG 可直接抽样；H.264/H.265 预览按需使用 FFmpeg，部分卷需要前一卷或随机访问帧。普通视频建议另备 FFprobe。缺少传感器时间时不会按帧率伪造。

* ``report.json`` 和每卷 ``recording.json`` 用于核对结构、通道与导出位置。退出码 2 仍可能保留可读前缀；``source_complete=null`` 不代表无丢帧。详见 :doc:`recording-tools`。
* 中断时直接导出原始 ``.rbr.part``，保留错误和 ``valid_bytes``，不要补写结束记录或覆盖以前的导出。
* 分卷按录制卷号排序，不按改过的文件名排序。预览跨卷取样，空卷不占名额；``written_count`` 是写出的文件数，``count`` 可能包含无法解码的记录。能预览不代表录制完整。
* ``spatial.json`` 保留标定、时间和已有位姿；``totals.valid_poses`` 包括所有卷的有效观测。优先使用 ``records.jsonl`` 中的源、流与订阅身份，合法流重启不误报为丢样；独立 CSV 缺失的身份保持未知。轨迹按卷和边界分开，不是全局优化后的相机地图。

.. raw:: html

   </details>

.. _neo-spatial:

Neo Spatial · 三维重建与展示
--------------------------------

把实拍素材做成可查看的三维成果：写实浏览、可编辑模型，或已有地图与点云的展示。AI 根据视角覆盖、电脑条件和目标选择方法，不限定某种软件或算法。

**这样使用：** 手动调用 ``neo-spatial``，然后说：

   用 room.tar 还原一个可编辑的房间，让我能在浏览器查看。请多视角对照实拍，检查布局与细节，标出推测部分。

完整场景还原会在宿主支持时采用多 Agent 交叉检查，修正后复核；不支持时明确说明，改用分角色复核。未拍到的区域不能冒充实测，没有独立尺度依据的单目模型不能直接量尺寸。

.. raw:: html

   <details class="computer-help" id="spatial-details"><summary>多视角审查、技术路线与文件验收</summary>

**尽量还原，而不是尽量补满。** 对完整场景或高还原度任务，主 Agent 负责制作与整合，独立子 Agent 分别审查空间结构和视觉细节。检查应关联原始帧、机位或物件，不是互相认可一份文字总结。需对照不同方向、正常视高和关键遮挡位置，核对门窗、玻璃与墙、物体朝向、遗漏和重复物件、材质及尺度关系；修正后重新检查。简单点云转换或数据检查无需强制多人。

子 Agent 与主 Agent 遵守相同的数据授权；多 Agent 不代表允许把原图发给外部模型。可观测的细节尽量还原，看不清或互相矛盾的部分标明，不为通过验收编造表面。宿主不支持子 Agent 时采用分角色的多轮复核，如实注明没有独立 Agent 审查。

可以从录制包、已有地图、点云或模型开始。写实浏览可选择高斯渲染，可编辑资产可用 Blender 等工具。已有 VIO 也要检查漂移和回环。``python neo.py runtime`` 查看本地环境；基础安装不自动下载三维软件或模型。

包内 ``knowledge/spatial.md`` 提供开放路线和验收建议，``examples/indoor.md`` 记录一个室内案例。``examples/sparse.py`` 是可选的双球校正、稀疏建图和全局光束法平差示例，需要额外依赖，不是完整场景生成器。

已有自包含、未压缩 GLB 时，可创建离线旋转查看页：

.. code-block:: console

   python neo.py view room.glb -o run/web
   python neo.py artifacts room.glb run/web/Open_Scene.html -o run/checks

用支持 WebGL 2 的新版浏览器打开 ``Open_Scene.html``，实际测试旋转、缩放和复位。文件检查不能代替实际查看。示例页不含室内行走或高斯渲染；应用页实验室漫游还经过建模、人工核对和专门的导航设计。

.. raw:: html

   </details>

.. _neo-mcp:

本地 MCP · 可选
---------------

让 AI 直接调用本地工具：检查和导出录制包、抽取样本、查看后台任务。默认关闭；技能和命令行不依赖它。

**这样使用：** 需要工具直连时，告诉助手：

   仅在本次会话启用 Neo 的本地 MCP，工作区限于这个项目。先不要连接设备。

.. raw:: html

   <details class="computer-help" id="mcp-details"><summary>可选依赖、配置与授权</summary>

经授权后，在独立环境安装可选依赖：

.. code-block:: console

   python -m venv .venv
   .venv/bin/python -m pip install -r mcp/requirements.txt

Windows 使用 ``.venv\Scripts\python.exe``。以下适用于支持 ``mcpServers`` 的客户端；替换三处绝对路径。其他宿主按实际格式填写相同命令和参数。安装器不会修改 MCP 配置。

.. code-block:: json

   {
     "mcpServers": {
       "robobaton-neo": {
         "command": "/absolute/toolkit/.venv/bin/python",
         "args": ["/absolute/toolkit/mcp/server.py", "--workspace", "/absolute/project"]
       }
     }
   }

只在需要的会话启动，使用标准输入输出，不开放监听端口。工作区需已存在且仅含可信输入。完成后台任务后先取回结果再退出；取消任务可能留下部分文件。

默认禁止设备访问。读取设备才追加 ``--device`` 和获准的地址；启停录制还需 ``--allow-recording``、该次调用的 ``confirm: true`` 及用户明确授权。

.. raw:: html

   </details>

.. _neo-privacy:

隐私与排查
----------

工具在本机处理文件；你的 AI 助手仍可能使用云端模型。分享图像或位置、连接设备、安装额外软件前，先确认权限。

.. raw:: html

   <details class="computer-help" id="troubleshooting-details"><summary>更新、卸载与常见问题</summary>

* **找不到技能：** 重新检查宿主和安装路径，并新开会话。不同内容的同名技能不会覆盖。
* **移动、升级或卸载：** 先备份并移出属于本工具包的技能目录。Codex 与 OMP 共用目录；手动配置过 MCP 时，同步更新路径或移除配置。
* **没有轨迹：** 检查是否录制里程计、位姿是否为空。重叠图像仍可尝试视觉建图，只有 IMU 不能还原房间。
* **JPEG 灰度冲突：** 检查已有订阅及 ``info --section gray_jpeg`` 的 ``fps`` 与 ``available_fps``。VIO 运行时 60 fps 可能不可用；获准后选择 30 fps 或改用原灰，不自动改档。
* **没有 TF 卡：** 可在设备网页选 USB 浏览器保存，停止后下载 ZIP。预检 ``untested`` 不是写卡通过。
* **首张灰度很暗：** 同一次订阅内连续采样对比，不要每次重连只取首帧。保留原图与时间头。
* **采样中途断流：** ``ok=false``、``received`` 和 ``capture.json`` 保留完整样本前缀及时间头，换新目录重连。首个样本前失败不代表取得数据。
* **实收帧率较低：** ``complete`` 只表示收够数量。检查 ``timing.observed_hz`` 与 ``sequence_discontinuities``；高速 MJPEG 可跳号，原灰抽样的传感器序号步长不等于丢帧。
* **整次下载不完整：** 核对 ``result.json`` 的 ``volumes``、缺卷范围和各段配置。首卷可能在收到第一张彩色图前结束，即便后续可解码也要保留警告。

.. raw:: html

   </details>
