# 新题材的照片预演

`scripts/trace.py` 是可选的照片预演器。它把推拉、跨镜描线、关键帧变形、端点渐细、可选尾版与声音合成预览，可加出透明线条、尾版和干净底片。实拍视频跟踪、三维运镜、粒子、调色和**交叉处遮挡擦除**在各自的合成工程里完成。完整参考片的精细透视和交叉动画另有逐镜定制。

## 首次使用

选带 NumPy、OpenCV 的 Python 3 环境。编码需要有 libx264、AAC 的 FFmpeg，可从 PATH 或 Python 的 `imageio-ffmpeg` 找到。透明层另需 prores_ks；若在尾版层 `endcard` 里叠加文字，另需安装 `pillow`。新环境可在项目自己的虚拟环境里安装 `numpy opencv-python-headless imageio-ffmpeg`（如需尾版文字再加 `pillow`）。以下假定当前目录为新的工作区，按你使用的平台任选一行设置 `skill_dir`：

```sh
# 按你使用的平台选一行（解压到其他位置时改为实际路径）：
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/trace-film"          # Codex
# skill_dir="$HOME/.claude/skills/trace-film"                      # Claude Code
# skill_dir="$HOME/.gemini/config/skills/trace-film"               # Antigravity

plan="$skill_dir/assets/clock/plan.json"
python3 -B "$skill_dir/scripts/trace.py" "$plan" --check
python3 -B "$skill_dir/scripts/trace.py" "$plan" --grid ./clock-grid
python3 -B "$skill_dir/scripts/trace.py" "$plan" --check --contact ./clock-qc.jpg
python3 -B "$skill_dir/scripts/trace.py" "$plan" --width 540 --out ./test-clock
python3 -B "$skill_dir/scripts/trace.py" "$plan" --layers --out ./master-clock
```

相对输出路径落在工作区，安装目录只用于读取。换成自己的项目时，把 `plan` 变量改成该项目的配置文件路径。`--check` 只读入照片与参数并验证逐帧几何，成片仍需目检。输出目录如已有同名结果会拒绝覆盖。

## 先看五镜实验

[范例](../assets/clock/plan.json) 是 1080 方画幅，25 fps，8 秒。内有五张已裁切并调色的照片、[出处](../assets/clock/credits.txt) 和合成音效。只需试动作时，可直接用它验证环境。要做新片时，另存计划，替换图片、署名和声音。

| 帧区间 | 底片 | 观察点 |
| --- | --- | --- |
| 0–35 | 砂轮 | 刚接触金属时起笔，弧线跟砂轮推近 |
| 36–75 | 飞轮 | 把弧线放大并闭合，退到屏幕坐标形成表圈 |
| 76–107 | 钢缆 | 分针沿斜缆生长，表圈保持稳定 |
| 108–139 | 吊钩 | 垂直缆线长出时针，两根指针共用同一个轴心 |
| 140–199 | 晚霞 | 表圈收到天空留白处，中心点补齐。最后的指针角度对应 18 点 09 分 |

## 换成新图形

1. **裁切与量坐标**：先按项目画幅裁好每张照片，或在镜头里写可选字段 `"crop": [cx, cy, zoom]`（裁切中心归一化坐标 0..1、放大倍数 ≥1，越界自动夹回图内）由脚本按目标画幅自动裁切。**所有笔画坐标始终以裁切后的画面为准。**可用 `--grid DIR` 导出每镜 0.05 归一化坐标网格和总览图，直接读数填 `points`。左上是原点，向右为正 X，向下为正 Y，坐标除以各自宽高。照片如有明显透视就用折线或增加曲线采样点。
2. **画幅、帧率与署名**：`size` 是偶数宽高，`fps` 为整数。可选 `rgb` 统一线色，`audio` 读本地音频，`credits` 为 UTF-8 署名文本。文件相对配置所在目录定位。音轨按片长截取或补静音，预先做好尾音。
3. **镜头运镜**：`shots` 按播放顺序排列。每镜有 `file` 和正整数 `frames`，可选 `crop`。填 `ref` 1–42 可按该镜实测运镜重采样；或填 `camera`，各行 `[倍率,水平偏移占画宽,竖直偏移占画高]` 在本镜首尾之间等时插值。两者都省略即固定。43 镜是多层合成，单幅照片请自设运动。偏移每轴不能超过 `(倍率−1)/2`。
4. **笔画时序与形态**：每条 `strokes` 的 `draw` 为全片的起笔帧和完成帧，`end` 为出点帧且不含这帧，省略则一直保留。`fade` 指出点前淡出几帧。`width` 以短边为单位。时间从第 0 帧算起，笔画可以跨镜，不随切点自动清除。
   - **闭合轮廓自动对齐**：相邻两个关键帧若都是闭合折线（首尾点重合），脚本默认自动寻找对应点距离最小的循环起点与绕行方向，防止跨镜变形拧转打结。需要关闭时设 `"align": false`。开放路径不受影响。
   - **端点渐细**：可选 `"taper": [起点比例, 终点比例]`（0..1，默认 `[1, 1]`），沿弧长前/后 25% 将端点平滑收细到指定宽度比例（如刀尖或火花尖端）。
5. **关键帧与附着**：在 `keys` 里按递增的全局帧 `f` 写几何形态。可用 `points` 折线，或 `arc` 椭圆弧 `[中心X,中心Y,水平半径,竖直半径,起始角度,结束角度]`。0° 向右，顺时针为正。真圆需满足水平半径乘画宽等于竖直半径乘画高。闭合折线在终点重写起点。折线与弧可以互变，路径按弧长对齐，关键转折错位时拆成独立笔画。每个形态的 `attach` 默认为 1，沿用当前底片的推拉和平移；0 表示屏幕锁定。两个形态之间缓动，区间外保持首末形态。
6. **可选尾版层 `endcard`**：顶层可加 `endcard` 对象，在指定帧起撤掉白线并独立叠入标准图案（带透明通道的 PNG；SVG 请先转为 PNG）和居中题字（需 Pillow）。图案和文字不受底片推拉影响。

```json
{
  "shots": [
    {"file": "photo.jpg", "frames": 60, "crop": [0.5, 0.48, 1.15], "ref": 1}
  ],
  "strokes": [
    {
      "draw": [4, 24], "width": 0.006, "taper": [0.2, 0.2], "align": true,
      "keys": [
        {"f": 4,  "points": [[0.15, 0.74], [0.72, 0.25]]},
        {"f": 28, "points": [[0.20, 0.47], [0.80, 0.47]], "attach": 0}
      ]
    }
  ],
  "endcard": {
    "start": 38,
    "clear_strokes": true,
    "image": "logo.png",
    "image_box": [0.5, 0.42, 0.32],
    "image_fade": [40, 50],
    "text": "一句短句",
    "font": "/path/to/font.ttc",
    "text_pos": [0.5, 0.74],
    "text_size": 0.06,
    "text_fade": [44, 54]
  }
}
```

## 校片与输出

- `--grid DIR`：为每个镜头输出带 0.05 归一化网格的图和 `overview.jpg` 总览，不编码视频。
- `--contact FILE`：自动抽取每个切点前后 2 帧（`cut-2 / cut / cut+2`）、每条笔画完成帧、尾版关键帧与末帧，拼出带帧号和秒数的校片接触表。可配 `--check` 单独快速出图，也可与 `--out` 一起运行。
- `--out DIR`：`preview.mp4` 是合成预览。加 `--layers` 另有 `plate.mp4` 无线底片、`strokes.mov` 透明 ProRes 4444 线条层；若配置了 `endcard`，另独立输出 `endcard.mov` 透明尾版层（不包含在 `strokes.mov` 内）。各路均从零帧叠合且不含音轨。
- 预演器负责几何与运动，照片色调要预先匹配，交叉处遮挡擦除在独立合成工程中完成。导出后检查真实解码帧数、音画、回闪与透明通道。
