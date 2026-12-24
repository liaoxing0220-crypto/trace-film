# Trace Film

[简体中文](#简体中文) · [English](#english)

## 简体中文

一个从《一锤一镰》提炼出来的 Codex 技能。先在实物上找到一条边，再用构图、运镜和剪辑把这条边交给下一个场景。不同实物逐笔拼出同一个图形，直到观众看清完整轮廓。

![《一锤一镰》关键帧](trace-film/references/frames.jpg)

### 看案例

- **《一锤一镰》**。焊条、钢缆和锻件接力画出锤头，砂轮、飞轮和田间车辙续出镰刀弧线。[导演笔记](trace-film/references/directing.md) · [三层对照视频（Release 下载）](https://github.com/liaoxing0220-crypto/trace-film/releases/download/v1.0-media/study.mp4) · [43 镜镜头表](trace-film/references/shots.csv)
- **《18 点 09 分》**。8 秒方屏试片。砂轮和飞轮接成表盘，斜钢缆和吊钩垂线接出两根指针。[试片](examples/clock-1809.mp4) · [五镜预演配置](trace-film/assets/clock/plan.json)
- 需要逐帧对照时，先从 [v1.0-media Release](https://github.com/liaoxing0220-crypto/trace-film/releases/download/v1.0-media/study.mp4) 下载 `study.mp4` 放进 `trace-film/references/` 目录，再用本地浏览器打开 [逐镜参考页](trace-film/references/study.html)。可以慢放、逐帧查看、单镜循环，在成片、底片和轮廓之间切换。

### 安装技能

把仓库内的整个 `trace-film/` 文件夹放到对应 Agent 平台的 `skills/` 目录下，保留完整目录结构以便按需读取分镜、逐帧运镜、素材署名和预演配置：

- **Codex**：`~/.codex/skills/trace-film/`
- **Claude Code**：`~/.claude/skills/trace-film/`
- **Antigravity**：`~/.gemini/config/skills/trace-film/`

> 用 $trace-film 做一支 15 秒竖屏《回家》。让衣架、门框和亮窗逐步拼出一间屋子，先给三个实物能接上的转场。

[查看技能说明](trace-film/SKILL.md)

### 跑照片预演

预演器支持静帧照片推拉、线条逐步生长、跨镜变形和可选音效。它能额外导出无线底片与透明 ProRes 4444 线条层。动态实拍需要在剪辑或合成工程里另做跟踪。

在仓库根目录使用已装好 NumPy、OpenCV 和 FFmpeg 的 Python 环境运行。

```sh
python3 -B trace-film/scripts/trace.py trace-film/assets/clock/plan.json --width 540 --out clock-preview
```

也可以安装 `numpy opencv-python-headless imageio-ffmpeg`，由脚本调用 Python 包附带的 FFmpeg。[完整用法](trace-film/references/render.md)

### 许可与素材出处

本仓库中的代码与技能说明按 [MIT 许可](LICENSE) 发布。`references/` 与 `examples/` 内的参考视频和图片混合了第三方纪实摄影与生成画面，不适用 MIT 许可；照片经过裁切、调色或翻转，均沿用各自原始许可（其中包含 CC BY-SA 许可照片，相关衍生视频需按相同方式共享）。参见 [原片署名](trace-film/references/credits.txt) 和 [时钟试片署名](trace-film/assets/clock/credits.txt)。

## English

Trace Film is a Codex skill for short films where a symbol takes shape across live-action scenes. It starts with a line on a real object. Framing, camera motion, and match cuts carry that line from one setting to the next until the audience recognizes the completed shape.

### Watch the examples

- **One Hammer, One Sickle**. A welding rod, a steel cable, and forged steel trace the hammer. A grinding wheel, a flywheel, and tracks in a field carry the curve of the sickle. [Director’s notes in Chinese](trace-film/references/directing.md) · [Three-layer comparison video (Release download)](https://github.com/liaoxing0220-crypto/trace-film/releases/download/v1.0-media/study.mp4) · [43-shot breakdown](trace-film/references/shots.csv)
- **18:09**. This eight-second square study builds a clock from a grinding wheel, a flywheel, a diagonal cable, and a hanging hook. [Watch the study](examples/clock-1809.mp4) · [Five-shot plan](trace-film/assets/clock/plan.json)
- For frame-by-frame inspection, download `study.mp4` from the [v1.0-media Release](https://github.com/liaoxing0220-crypto/trace-film/releases/download/v1.0-media/study.mp4) into `trace-film/references/`, then open the [shot player](trace-film/references/study.html) in a local browser. Slow down, step frame by frame, loop a shot, or switch between the finished image, clean plate, and line layer.

### Install the skill

Copy the entire `trace-film/` folder into your agent platform's `skills/` directory, keeping its folder structure so the agent can load the shot breakdowns, frame-by-frame camera data, media credits, and example plan on demand:

- **Codex**: `~/.codex/skills/trace-film/`
- **Claude Code**: `~/.claude/skills/trace-film/`
- **Antigravity**: `~/.gemini/config/skills/trace-film/`

> Use $trace-film to storyboard a 15-second vertical film about coming home. Let a clothes hanger, a doorframe, and a lit window build the outline of a house. Start with three cuts that match real objects.

[Read the skill](trace-film/SKILL.md)

### Render a still-photo preview

The renderer animates stills, draws lines across cuts, and supports optional sound. It can also export clean plates and transparent ProRes 4444 line layers. Track moving footage in your editing or compositing project.

From the repository root, run the following in a Python environment with NumPy, OpenCV, and FFmpeg.

```sh
python3 -B trace-film/scripts/trace.py trace-film/assets/clock/plan.json --width 540 --out clock-preview
```

You can also install `numpy opencv-python-headless imageio-ffmpeg` to use the bundled FFmpeg binary. [Renderer guide in Chinese](trace-film/references/render.md)

### License & media credits

Code and skill documentation in this repository are released under the [MIT License](LICENSE). Reference videos and images under `references/` and `examples/` include third-party documentary photography and generated imagery and are **not** covered by MIT; cropped, graded, or flipped photos retain their original licenses (including CC BY-SA works, so derivative videos using them must be shared under a compatible license). See [Main reference credits](trace-film/references/credits.txt) and [Clock study credits](trace-film/assets/clock/credits.txt).
