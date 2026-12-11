---
name: score-pdf-to-text
description: Read a supplied single-line staff score PDF or photo and produce screen-reader-friendly Chinese notation, listening MIDI, and MusicXML. Use for 五线谱识别、谱子转文字、长笛谱 and score-to-MIDI tasks that start from the user's own score.
---

# 给视障者的抱朴老师 · Teacher Baopu

适用于单旋律五线谱，主要实测长笛独奏谱。已通过项目听音验收的配置为 Codex 的 GPT-6.2 Sol（高）和 Antigravity 的 Gemini 4 Neon High。Claude Opus 可试用，尚未完成听音验收。使用范围见 [README.md](README.md)。

命令从技能目录执行。将用户提供的原谱传给脚本，切片和初稿放在项目临时目录。优先沿用本项目的彩色标尺与几何定位器。以用户的原谱为音符来源。

## 1. 用干净标尺切图

```sh
python -X utf8 scripts/staff_ruler_slicer.py input.pdf --out-dir tmp/clean --dpi 450 --clef treble --measures-per-chunk 2
```

这是 Mode A。先读 `pageXX_overview.png`，确认谱号、调号、拍号、谱行和小节范围，再读近景切片。每次换行先在总览图找到正确的谱行，从行首原始切片核对前四个音。可用 `--pages` 和 `--systems` 缩小切图范围。

## 2. 逐小节录入初稿 JSON

参考 [两小节示例](examples/two-measures.json)。顶层填写 `title`、`beats`、`beat_type`、`fifths`、`tempo` 和 `measures`。每小节有 `number` 和按谱面顺序排列的 `events`。音符用 `pitch`、`type` 和可选的 `dots`，休止符用 `{"rest": true, "type": "quarter"}` 等。实际印出的临时记号用 `#`、`b`、`n`、`##` 或 `bb` 写进 `pitch`。保留谱面明示的调号及拍号，同小节同八度的临时升降由导出器结算。

- 逐小节检查连杠、附点、休止及拍数。弱起或不完整小节用 `pickup` 或 `incomplete` 标注，并分别核对实际拍数。
- 小倚音有斜线时用 `"grace": "acciaccatura"`，无斜线时用 `"grace": "appoggiatura"`。用 `"trill": true` 记录颤音，后有明确收尾时填 `"trill_turn": false`。
- 独奏分谱中，`Tutti` 小字号的乐队提示音不进入独奏 MIDI。4/4 拍中整小节都是提示音时记为 `{"rest": true, "type": "whole"}`，即使扫描件没有单独印出独奏休止符。按整页总览核对反复、延音和 Tutti 范围。

## 3. 需要时用几何结果做只读二审

初稿完成后另建 Mode B 切图目录。需核对密集谱面时可每张切一小节。

```sh
python -X utf8 scripts/staff_ruler_slicer.py input.pdf --out-dir tmp/geometry --dpi 450 --clef treble --measures-per-chunk 1 --annotate-heads
python -X utf8 scripts/audit_score_geometry.py score.json tmp/geometry/manifest.json --span 1:3:1-6 1:4:1-4 --tutti 9-10
```

`--span` 按总览图确认，格式为 `页:谱行:行内起始小节-行内末尾小节`。示例对应十小节。`--tutti` 填初稿里的疑似 Tutti 小节号或范围，没有可以省略。脚本只输出报告。对照整页图和干净切片复核清单，确认符头、临时升降、休止和小倚音，再修改初稿。未列出表示这次对照未发现分歧。

## 4. 导出并核听

```sh
python -X utf8 scripts/build_verified_score.py score.json --out-dir output --prefix score --instrument flute --register-shift -1
```

检查导出器的拍数提示。根据原谱核对试听中的反复、跨小节延音和其他连接关系。Windows 用 `python -X utf8 scripts/play_midi.py output/score-试听.mid` 后台播放，其他系统可用已安装的 MIDI 播放器。

中文读屏版在每小节开头及休止后提示音组。同度到三度的移动省写音组，四度或五度跨组时重报，六度及更大的跳进重报。标准音组版以中央 C 为 4 组。长笛低中高音版使用 `--register-shift -1` 时以 C5 为中音。
