# Trace Film

[简体中文](#简体中文) · [English](#english)

## 简体中文

一个从《一锤一镰》提炼出来的 Codex 技能。先在实物上找到一条边，再用构图、运镜和剪辑把这条边交给下一个场景。不同实物逐笔拼出同一个图形，直到观众看清完整轮廓。

![《一锤一镰》关键帧](trace-film/references/frames.jpg)

### 看案例

- **《一锤一镰》**。焊条、钢缆和锻件接力画出锤头，砂轮、飞轮和田间车辙续出镰刀弧线。[导演笔记](trace-film/references/directing.md) · [三层对照视频](trace-film/references/study.mp4) · [43 镜镜头表](trace-film/references/shots.csv)
- **《18 点 09 分》**。8 秒方屏试片。砂轮和飞轮接成表盘，斜钢缆和吊钩垂线接出两根指针。[试片](examples/clock-1809.mp4) · [五镜预演配置](trace-film/assets/clock/plan.json)
- 克隆或下载仓库后，用本地浏览器打开 [逐镜参考页](trace-film/references/study.html)。可以慢放、逐帧查看、单镜循环，在成片、底片和轮廓之间切换。

### 在 Codex 里用

把仓库内的整个 `trace-film/` 文件夹放在个人 Codex 的 `skills/` 目录下。默认路径为 `~/.codex/skills/trace-film/`。保留目录结构，技能会按需读取分镜、逐帧运镜、素材署名和预演配置。

> 用 $trace-film 做一支 15 秒竖屏《回家》。让衣架、门框和亮窗逐步拼出一间屋子，先给三个实物能接上的转场。

[查看技能说明](trace-film/SKILL.md)

### 跑照片预演

预演器支持静帧照片推拉、线条逐步生长、跨镜变形和可选音效。它能额外导出无线底片与透明 ProRes 4444 线条层。动态实拍需要在剪辑或合成工程里另做跟踪。

在仓库根目录使用已装好 NumPy、OpenCV 和 FFmpeg 的 Python 环境运行。

```sh
python3 -B trace-film/scripts/trace.py trace-film/assets/clock/plan.json --width 540 --out clock-preview
```

也可以安装 `numpy opencv-python-headless imageio-ffmpeg`，由脚本调用 Python 包附带的 FFmpeg。[完整用法](trace-film/references/render.md)

### 素材出处

参考片混合纪实摄影和生成画面。照片有裁切、调色或翻转，沿用各素材原有许可。参见 [原片署名](trace-film/references/credits.txt) 和 [时钟试片署名](trace-film/assets/clock/credits.txt)。

## English

Trace Film is a Codex skill for short films where a symbol takes shape across live-action scenes. It starts with a line on a real object. Framing, camera motion, and match cuts carry that line from one setting to the next until the audience recognizes the completed shape.

### Watch the examples

- **One Hammer, One Sickle**. A welding rod, a steel cable, and forged steel trace the hammer. A grinding wheel, a flywheel, and tracks in a field carry the curve of the sickle. [Director’s notes in Chinese](trace-film/references/directing.md) · [Three-layer comparison video](trace-film/references/study.mp4) · [43-shot breakdown](trace-film/references/shots.csv)
- **18:09**. This eight-second square study builds a clock from a grinding wheel, a flywheel, a diagonal cable, and a hanging hook. [Watch the study](examples/clock-1809.mp4) · [Five-shot plan](trace-film/assets/clock/plan.json)
- Clone or download the repository and open the [shot player](trace-film/references/study.html) in a local browser. Slow down, step frame by frame, loop a shot, or switch between the finished image, clean plate, and line layer.

### Use it in Codex

Copy the entire `trace-film/` folder into your personal Codex `skills/` directory. The default location is `~/.codex/skills/trace-film/`. Keep its folder structure so Codex can find the shot breakdowns, frame-by-frame camera data, media credits, and example plan.

> Use $trace-film to storyboard a 15-second vertical film about coming home. Let a clothes hanger, a doorframe, and a lit window build the outline of a house. Start with three cuts that match real objects.

[Read the skill](trace-film/SKILL.md)

### Render a still-photo preview

The renderer animates stills, draws lines across cuts, and supports optional sound. It can also export clean plates and transparent ProRes 4444 line layers. Track moving footage in your editing or compositing project.

From the repository root, run the following in a Python environment with NumPy, OpenCV, and FFmpeg.

```sh
python3 -B trace-film/scripts/trace.py trace-film/assets/clock/plan.json --width 540 --out clock-preview
```

You can also install `numpy opencv-python-headless imageio-ffmpeg` to use the bundled FFmpeg binary. [Renderer guide in Chinese](trace-film/references/render.md)

### Media credits

The main reference combines documentary photography and generated imagery. Some photos have been cropped, graded, or flipped. Each photo retains its original license. [Main reference credits](trace-film/references/credits.txt) · [Clock study credits](trace-film/assets/clock/credits.txt)
