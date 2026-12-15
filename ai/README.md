# RoboBaton Neo AI Toolkit

**中文** · 三个按需调用的技能和一个可选的本地 MCP。直接用现有录制文件时，不需要连接设备、GPU、Blender 或 MCP。基础工具需要 Python 3.11+，仅用标准库和随包提供的公开 SDK 客户端。此包不含固件、录制样本、场景模型或训练权重。

**推荐开始方式：** 将[中文使用指南](https://hessian-matrix.github.io/RoboBaton_Neo_docs/zh/docs/ai-toolkit.html)的链接交给能操作本机的 AI 助手，说：“请阅读本页，帮我安装 RoboBaton Neo Skills，检查结果并说明如何使用。不要连接设备或上传数据。”安装后新开会话，手动调用需要的技能。完整场景还原在宿主支持时使用多 Agent、多视角交叉检查；不支持时说明并采用分角色复核。

<details>
<summary>手动安装与调用详情</summary>

1. 在解压前，对比下载页的 `.zip.sha256` 与本机计算结果：Windows PowerShell 用 `Get-FileHash .\robobaton-neo-ai.zip -Algorithm SHA256`，macOS 用 `shasum -a 256 robobaton-neo-ai.zip`，Linux 用 `sha256sum robobaton-neo-ai.zip`。不同则停止。完整解压到固定位置，进入含 `install.py` 的目录。保留这个目录，技能会引用它。
2. 在下表选一个宿主。用对应名称替换示例中的 `codex`。先检查与预览，再安装、复查。只要一个技能时，每行都加上例如 `--skill neo-data`。不要把 `<host>` 当成命令的一部分。Windows 也可用 `py -3.11`，其他系统可用 `python3`。
3. 重开宿主会话，手动调用一个技能并给出本地路径。普通聊天不需要这些技能。示例：`$neo-data 检查 D:/captures/room.tar，找出缺失通道并抽取 6 张预览图。` 只需离线工具可直接用 `python neo.py --help`。本地工具不会上传文件；另行检查你所用 AI 服务会收到哪些对话、工具输出和图片。

| Host / 宿主 | `--host` | Installed under / 安装位置 | Manual invocation / 显式调用 |
|---|---|---|---|
| Claude Code | `claude` | `~/.claude/skills` | `/neo-device` · `/neo-data` · `/neo-spatial` |
| Codex | `codex` | `~/.agents/skills` | `$neo-device` · `$neo-data` · `$neo-spatial` |
| OMP | `omp` | `~/.agents/skills` | `/skill:neo-device` · `/skill:neo-data` · `/skill:neo-spatial` |

```text
python install.py --host codex --check
python install.py --host codex --dry-run
python install.py --host codex
python install.py --host codex --check
```

`--check` 显示 `missing` 或 `installed`，不写入技能目录；不同内容的同名技能会中止安装。技能目录或其父目录存在符号链接、目录联接等重定向时也会拒绝安装；请使用明确的真实目录，不会跟随链接覆盖其他位置。升级、移动或卸载时，先备份并移出自己安装的 `neo-*` 目录。Codex 和 OMP 共用目录。其他宿主若不能保证显式调用，不要注册到自动发现目录；仅按需指定 `skills/技能名/SKILL.md`。不自动装依赖、配置服务或改设备。仅在授权后才启用下方可选 MCP。配置中使用绝对路径；默认只访问所选工作目录。不要将未审查的文件夹开放给工具。

</details>

## English

Choose **one** entry point: `neo-device` for development, live samples and recording; `neo-data` for inspection, export and timing; or `neo-spatial` for an evidence-based reconstruction or an existing model. These are peer skills, not steps. MCP is optional. The installer never registers a service, connects to a device or installs other software. No GPU is required for the base tools.

**Recommended:** give the [English guide](https://hessian-matrix.github.io/RoboBaton_Neo_docs/docs/ai-toolkit.html) to an assistant with local file and command access: “Read this page, install RoboBaton Neo Skills, verify the installation and explain how to start. Do not connect devices or upload data.” Open a new session and invoke the skill explicitly. Full-scene reconstruction uses independent multi-agent, multi-view review where supported; otherwise the assistant discloses role-based self-review.

<details>
<summary>Manual installation and invocation</summary>

Check the downloaded ZIP against the separate SHA-256 before extraction (`Get-FileHash` on Windows, `shasum -a 256` on macOS or `sha256sum` on Linux). Stop on mismatch. Extract the whole folder to a permanent location and open a terminal there. Use Python 3.11+. Choose **one** host: `claude`, `codex` or `omp`. For example, with OMP:

```text
python install.py --host omp --check
python install.py --host omp --dry-run
python install.py --host omp
python install.py --host omp --check
```

To choose just one skill, append e.g. `--skill neo-spatial` to each line. `--check` reports `missing` or `installed`; `--dry-run` previews without writing. Review the paths. Reopen the host and invoke manually: Claude Code `/neo-spatial`, Codex `$neo-spatial`, or OMP `/skill:neo-spatial`, followed by your task. Check the host's data-sharing settings before providing tool output or images to any model.

The installed descriptors refer to this folder. To move, upgrade or uninstall, back up and move out only the installed skill directories first. Existing differing copies will not be replaced. Redirected skill directories and parents (symlinks or junctions) are refused; select an explicit real location. Codex and OMP share the same location. With another host, load the chosen `skills/NAME/SKILL.md` manually; do not put it in auto-discovery unless the host enforces explicit invocation.

</details>

<details>
<summary>Local CLI tools / 本地命令行</summary>

```text
python neo.py --version
python neo.py inspect room.tar
python neo.py export room.tar -o run/export
python neo.py preview run/export --channel color --count 6 -o run/preview
python neo.py spatial run/export -o run/evidence
```

Use new output folders. Select `gray` for grayscale. Raw RBR1 inputs use the included public reader. Supply all browser ZIP volumes together. SDK `report.json` and `records.jsonl` are authoritative; `recording.json` links to each export. `spatial.json` retains recorded poses, not a solved map. An exit code of 2 can indicate incomplete data: check diagnostics before using a retained prefix. Unknown is not lossless. FFmpeg and FFprobe are optional for video. See `knowledge/recording.md`, `knowledge/neo.md`, `knowledge/device.md`, `knowledge/spatial.md` and `examples/indoor.md`. `examples/plan.json` is synthetic. Use `neo.py artifacts` for file-level checks; open and verify each real result separately.

输出目录必须是新目录。多卷 ZIP 一起传入，灰度预览选 `gray`。退出码 2 可能仍保留可用前缀；查看检查报告，未知不代表无丢帧。视频预览按需使用 FFmpeg / FFprobe。`spatial` 分析已有观测，不从空轨迹捏造地图；`artifacts` 是文件检查，不代替实际打开验收。三维示范和方案选择见 `knowledge/spatial.md`，合成示例不能代替用户场景。

</details>

<details>
<summary>Optional MCP setup / 可选 MCP 配置</summary>

Only when requested, create a separate environment and install the optional dependency. Use `.venv/Scripts/python.exe` instead of `.venv/bin/python` on Windows. An MCP client launches the interpreter and arguments below via **stdio**. This is not a web server. Do not enable automatic startup in unrelated sessions.

```text
python -m venv .venv
.venv/bin/python -m pip install -r mcp/requirements.txt
```

```json
{
  "mcpServers": {
    "robobaton-neo": {
      "command": "/absolute/toolkit/.venv/bin/python",
      "args": ["/absolute/toolkit/mcp/server.py", "--workspace", "/absolute/project"]
    }
  }
}
```

Adapt the server entry to the client's configuration format. No entry is installed automatically. The project must exist; use an isolated workspace for trusted local data. Without `--device` all device calls are disabled. Adding `--device` and an approved HTTP(S) origin permits reads. Starting/stopping TF recording also requires `--allow-recording`, human authorization and `confirm: true`. Never retry an uncertain write blindly. Stop the session to close the server; collect background exports first. See `knowledge/device.md` for operational boundaries.

示例为支持 `mcpServers` 的客户端配置，其他宿主按实际格式填写命令和参数。安装器不写此配置。未指定 `--device` 时不能访问设备；增加已批准的地址才可读取。录制启停还需 `--allow-recording`、用户明确授权和 `confirm: true`。服务退出后未完成的后台导出会被取消；保留原文件并换新目录重试。

</details>

The ZIP contains `VERSION`, a per-file `manifest.json`, reviewed SDK modules and Three.js with its license (`web/three-LICENSE.txt`). A source checkout reuses `source/_sdk/SDK` and `site/` instead of duplicating those files. Run `python -m unittest discover -s tests` from the checkout's `ai` directory for local regression tests.
