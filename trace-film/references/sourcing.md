# 真实摄影素材检索与署名指南

做实景描线短片时，尽量优先使用高分辨率的真实纪实摄影，仅在真实图库难以找到严格正交几何微距（如特定角度的端面切口或接触火花）时用生成画面补位，并在交付中如实标注范围。

## 1. 优先来源：Wikimedia Commons 分类浏览

在 Wikimedia Commons 找图时，**按分类浏览（`Category:...`）通常比关键词全文搜索准确得多**（关键词常命中图表、地图或仅正文提及该词的无关照片）。

推荐通过 MediaWiki API 一次拉取候选照片的宽高、MIME 类型、作者与许可元数据，先拼缩略图接触表目检，再仅下载入选的高清版本：

```text
GET https://commons.wikimedia.org/w/api.php
  ?action=query
  &format=json
  &generator=categorymembers
  &gcmtitle=Category:Railway_bridges_in_China
  &gcmtype=file
  &gcmlimit=25
  &prop=imageinfo
  &iiprop=url|size|mime|extmetadata
  &iiurlwidth=640
```

请求礼仪与稳定性：
- 必须携带带项目说明的自定义 `User-Agent`（例如 `TraceFilmResearch/1.0 (https://github.com/your-org/your-repo)`），不要伪装浏览器或留空。
- 每次 API 请求之间间隔约 **1 秒**；遇到 `HTTP 429 Too Many Requests` 时按 `3s / 6s / 9s` 退避重试，不要并发轰炸。
- 拉取高分辨率底片时，可先用 `iiurlwidth=2200` 获取适合 1080p 推拉的高清派生图，避免反复下载几十 MB 的原始扫描图。

## 2. 选图与几何筛查标准

- **分辨率底线**：优先选择宽度 ≥ 成片画幅（如 1080p 选 ≥ 1920px，且留出推拉或裁切余量）的位图（JPEG/PNG），过滤低清小图和带明显水印、广告牌、日期戳的照片。
- **几何可读性**：目标几何（直边、圆弧、拱顶、中轴线、地平线）必须清晰、对称或有明确透视规律，且前景少遮挡；背景反差太碎的照片先淘汰。
- **先看网格再裁切**：拿到候选图后，先用 `trace.py --grid DIR` 输出 0.05 归一化坐标网格图，目检后再决定每镜的 `crop: [cx, cy, zoom]` 和 `points` / `arc` 锚点。不要靠脑补估坐标。
- **真照片统色**：多源实拍混剪前，先统一压低数码照片刺眼的过饱和杂色，统一暗部与亮部明暗对比，旧黑白照片保留自身颗粒。

## 3. 署名记录与许可合规

下载每张入选照片时，同步从 `extmetadata` 或文件详情页记下完整信息，**不要等成片做完再回头补找**：
- 原始文件名
- 作者 / 摄影师
- 许可证简称与许可链接
- 文件原页面 URL（`descriptionurl`）
- 在本片中出现的镜号与时间点

### 署名行模板（与 `credits.txt` 一致）

```text
《片名》 · 真实纪实摄影与少量生成画面混剪。照片经过裁切、调色与二维推拉，沿用各自原始许可。人物不作背书。
01 0.00s 镜头简称 · 原始文件名.jpg — 摄影师名 | CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0 | https://commons.wikimedia.org/wiki/File:...
```

### 许可注意事项
- **CC BY-SA（署名-相同方式共享）**：凡混入 CC BY-SA 照片制作出的成片或对照视频，都属于衍生作品，公开分发时须保留署名并按相同或兼容许可分享。
- **CC BY / CC0 / Public Domain**：CC BY 需保留署名与修改说明；CC0 与公有领域仍建议标明出处。
- **人物肖像**：涉及可辨认的普通人或工作人员纪实照片时，在署名文件开头注明“**人物不作背书**”。
