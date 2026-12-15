---
name: score-pdf-to-text
description: 识别与复核 PDF、照片中的五线谱和简谱，按乐器与声部检查音符、演奏记号和结构，输出 MusicXML 及纯演奏试听。按需另做读屏文本、抱朴慢练和盲谱准备。
---

# Score PDF To Text (V2.8 — Zero-OMR Accessible Music Score Workflow)

使用范围和实测环境见 [项目说明](README.md)。录谱可参考 [两小节示例](examples/two-measures.json)。Windows 下可用 py -3.12，其他平台请换成实际的 Python 3.12 命令。

## 任务范围

第一阶段只做识谱、复核和校对用试听。优先按用户给出的乐器、编制和谱种归类。每次识谱或审核先读 [演奏记号复核](references/performance-marks.md)，执行通用检查和对应乐器专项。只要求分析漏识原因或修订规则时，检查指定局部即可，不生成整谱。

第二阶段仅在用户要求时进入，使用第一阶段核验稿制作抱朴、盲谱或读屏材料。不能等到报谱时再猜奏法。

## 两条识谱模式（按模型视觉细粒度按需选择）

- **Mode A（干净彩色标尺模式 — 适合细粒度视觉能力强的多模态大模型）**：
  - 运行 `staff_ruler_slicer.py` **不加 `--annotate-heads`**（纯 2px 穿透彩色五线标尺，画面干净、无框线干扰）。
  - **钢琴大谱表 / 柱式和弦必走 Mode A**（加 `--clef piano` 自动奇数行高音、偶数行低音）。
- **Mode B（纯几何辅助标注模式 — 适合轻量/通用多模态模型，或作为单旋律强制二审）**：
  - 运行 `staff_ruler_slicer.py` **加 `--annotate-heads`**，由纯 2D 几何算法 `notehead_locator.py` 自动测距标出音高、空心/实心/倚音、连杠与符尾、附点、品红升降框 `[ACC:#/b/n/?]` 及紫色休止符框 `REST(...)`。

## 硬性铁律（MUST Follow — 严禁偷懒跳过）

1. **严禁使用传统开源 OMR 引擎**（Audiveris、Oemer、Clarity-OMR 等）。
2. **【强制二次校验铁律 — 绝不可偷懒】**：
   - **所有单旋律五线谱（长笛、声乐、弦乐等）在导出交付前，必须完整走完三道闭环**：
     1. **一读**：基于高清彩色标尺切片完成初稿 JSON；
     2. **二审（强制，禁止跳过）**：运行 `staff_ruler_slicer.py --annotate-heads` 生成独立几何复核切片，并运行 `audit_score_geometry.py` 逐小节交叉核对音符数量、音高、临时升降号、休止符和小倚音。哪怕初稿拍数全对，也必须执行二审并对照原图裁定所有分歧，防止肉眼把“间里紧贴线边”的音偶发看偏半格；
     3. **三验**：运行 `build_verified_score.py` 执行 100% 精确拍数硬校验后方可导出交付。
   - **钢琴双手大谱表**：因上下紧贴的柱式和弦在 2D 几何形态上易粘连，走 **Mode A 干净标尺初读 → 逐小节左右手对齐与和声逻辑复核 → `build_verified_score.py` 双声部拍数硬校验**。
3. **严禁自己临时写去线/高倍率重切脚本，严禁联网搜 MIDI 猜谱**，一切以用户提供的原始 PDF/照片切片为准。
4. **Mode B 中严禁为凑拍数删除已清晰框出的绿/青色音头**；若拍数不对，优先复核连杠层数、附点、连音比例和紫色休止框。
5. **保守核对临时记号**：遇到 `[ACC:#/b/n/?]` 时必须放大看图确认 `#`/`b`/`n`（还原），同时留意密集十六分音符间隙中的印刷升降号；在有固定调号的曲子里遇到印刷还原号，必须显式写 `n`（如 `Fn4`、`Cn6`），避免被调号自动升降。
6. **古典倚音规则**：小音符符干/符尾**无斜线**一律标 `"grace": "appoggiatura"`（长倚音，向主音借拍）；**有明确斜线**才标 `"grace": "acciaccatura"`（短倚音）。双/多音连续装饰音按顺序连续写入。
7. **区分独奏与 `Tutti` 提示音**：独奏分谱中 `Tutti` 小字号乐队提示音不写入独奏旋律，整小节提示音记为全休止 `{"rest": true, "type": "whole"}`。
8. **中文与 UTF-8 安全**：Windows 下优先用具备完整依赖的 Python 3.12（`py -3.12 -X utf8`），全程显式 UTF-8 读写。

## 第一阶段：识谱与复核

所有脚本位于本技能 `scripts/` 目录。

### 步骤一：零 OMR 高清切图

- **五线谱（单旋律 — Mode A 干净标尺）**：
```bash
py -3.12 -X utf8 scripts/staff_ruler_slicer.py input.pdf --out-dir tmp/slices --dpi 500 --clef treble --measures-per-chunk 2
```

- **五线谱（钢琴大谱表 — 奇数行高音、偶数行低音）**：
```bash
py -3.12 -X utf8 scripts/staff_ruler_slicer.py input.pdf --out-dir tmp/slices --dpi 500 --clef piano --measures-per-chunk 2
```
*(若双手均为高音谱号，如车尔尼 599 前期练习曲，使用 `--clef treble`。)*

- **五线谱（Mode B 几何辅助标注 / 单旋律二审）**：
```bash
py -3.12 -X utf8 scripts/staff_ruler_slicer.py input.pdf --out-dir tmp/slices_modeb --dpi 500 --clef treble --measures-per-chunk 1 --annotate-heads
```

- **简谱（民乐 / 声乐 / 教学简谱按行切图）**：
```bash
py -3.12 -X utf8 scripts/jianpu_row_slicer.py input.pdf --out-dir tmp/jianpu_rows --dpi 450
```

可选参数：`--pages 1,2`、`--systems 1,2,3`（先看 `page01_overview.png` 确认行号和反复/引子位置）。

### 步骤二：逐小节精读、强制二审与 JSON 建档

1. 读 `page01_overview.png` 锁定调号、拍号、谱号、速度标记、强弱、反复与 `Tutti` 位置；每次换行先对照整页定位行首小节再核对前 4 个音。
2. 逐切片写入结构化 JSON（完整字段见 `RULES.md`）：
   - **单旋律 / 浪漫派复杂节奏**：支持任意 N 连音 `"tuplet": [actual, normal]`（如三连音 `[3,2]`、六连音 `[6,4]`、七连音 `[7,4]`、十连音 `[10,4]`、十一连音 `[11,6]`、十二连音 `[12,6]`）、中途转调（小节级 `"fifths"`）、多音连续倚音、延音连线（`tie_start`/`tie_stop`）、颤音、跳音、强弱记号。
   - **钢琴大谱表**：使用 `"parts": [{"id": "P1", "name": "右手", "clef": "treble", "measures": [...]}, {"id": "P2", "name": "左手", "clef": "bass", "measures": [...]}]`；和弦用 `"pitches": [...]` 与对应 `"fingers": [...]`（支持换指如 `"3-4"`）；单音用 `"finger"`；反复用 `"repeat_start"` / `"repeat_end"`。
   - **简谱（首调记谱）**：顶层写 `"notation": "jianpu"`、`"key_tonic": "D"`（如 `1=D`）、`"jianpu_base_octave": 4`；事件中直接写 `"jianpu": "3"`、`"#4"`、`"b7"`、`"1'"`（高八度点）、`"6,"`（低八度点）、`"0"`（休止），脚本自动精准换算为标准音高。
3. 每个声部逐小节记录可见记号、未见或待核。先保留符号形状、位置、对象和范围，再判读含义。\n4. **【单旋律五线谱必做】运行强制几何二审**：
```bash
py -3.12 -X utf8 scripts/audit_score_geometry.py score.json tmp/slices_modeb/manifest.json --span 1:1:1-4 1:2:1-4
```
逐条核对报告中列出的任何音高、数量、升降号或休止符分歧，回到高清原图裁定。\n\n5. **所有谱种必做独立记号二审**。先从无框原图反向追查记号，再比对初稿。逐声部核对数量、类别、挂靠音、方向、跨度、文字及生效范围。几何全绿或拍数正确也不能跳过。

### 步骤三：拍数校验与 MusicXML 导出

- **单旋律（长笛等）**：
```bash
py -3.12 -X utf8 scripts/build_verified_score.py score.json --out-dir tmp/export --prefix "曲名-段落" --instrument flute
```

- **钢琴双手（含反复展开）**：
```bash
py -3.12 -X utf8 scripts/build_verified_score.py score.json --out-dir tmp/export --prefix "曲名-段落" --instrument piano --expand-repeats
```

出谱与纯演奏复核可用以下命令。依赖和限制见 README。

```sh
python -X utf8 scripts/review_pair.py score.json output/score --sf bank.sf2
```

上述 build_verified_score.py 命令会同时生成辅助文件，保留在临时目录。只需识谱时可以直接调用 validate_and_resolve 和 build_musicxml，不制作报谱内容。

### 步骤四：回读与交付

对照原图、记号记录和导出的 MusicXML，核实各声部、音高、时值、记号及生效范围。默认交付可导入西贝柳斯的 MusicXML 和从同一份谱生成的纯演奏 MP3，明确说明待核点和无法模拟的奏法。用户另有范围要求时按当次要求。默认不启动播放器。

几何复核的 --span 按“页:谱行:行内起止小节”填写。独奏分谱可用 --tutti 9-10 指定疑似提示小节。

## 第二阶段：按需报谱

读屏文本见 RULES.md 第四节。

**抱朴读屏稿和语音稿**统一按原谱念音符时值，如“四分音符”“八分音符”“十六分音符”“附点八分音符”。以四分音符为一拍时，四分之一拍的单个普通音符念“十六分音符”，四分之三拍的单个普通音符念“附点八分音符”。报拍号、定位到小节中的第几拍时，照常用“拍”。连音、附点、延音线等照原谱口述。

抱朴逐音播报顺序为时值、音区、指法等演奏信息、唱名。相邻同类音可以共报一次时值，逐个交代音区、指法和唱名。双音交代同弹，并报出各自的音区和唱名。练习示范中，MIDI 与唱名均可放慢，保留原谱的相对时值。

抱朴版把本谱用到的指法盲文点位汇总成开头的指法表，整份谱开始前报一遍。谱内逐音报对应的指法名称。点位从确认适用的盲文规范按方读取。

制作抱朴慢练音频时，读 [抱朴慢练音频流程](references/baopu-audio.md)。用户提供参照稿或参考录音时，按其指定的文字、次序和音色制作。
