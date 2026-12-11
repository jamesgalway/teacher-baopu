# 给视障者的抱朴老师

**Teacher Baopu for Blind and Low-Vision Musicians**

把五线谱 PDF 或照片转换成中文读屏谱、试听 MIDI 和 MusicXML。面向视障音乐学习者，当前主要验证了**长笛等单旋律独奏分谱**。

## 实测环境与使用范围

截至 2026 年 12 月，本项目只把以下两种组合列为经过人工听音验证、适合按正式流程使用的环境。

| 客户端 | 实测模型与设置 |
| --- | --- |
| OpenAI Codex | GPT-6.2 Sol，推理强度「高」 |
| Google Antigravity | Gemini 4 Neon High |

Claude Opus 可作为试用候选，项目还没有完成对它的听音验证。其他已尝试的模型在项目样谱中错误较多，正式识谱请优先使用上表的配置。

实际验证包含海顿《小夜曲》长笛版全曲，以及莫扎特 K.313 第一乐章长笛独奏第 1 至 32 小节。莫扎特的结果在人工复核和修正后通过听音核对。单个样谱的结果不能作为其他曲目或模型的准确率。当前范围覆盖单声部五线谱的清晰 PDF 和部分扫描件。钢琴大谱表、和弦、多声部合谱与手写谱尚未完成验收。遇到反复、延音线和乐队提示音，仍需核对原谱及最终试听。

[海顿《小夜曲》长笛版全曲实测](examples/haydn-serenade-test.md)

- [打开全曲读屏文字谱](https://raw.githubusercontent.com/jamesgalway/teacher-baopu/main/examples/haydn-serenade-reader.txt)
- [下载全曲试听 MIDI](https://raw.githubusercontent.com/jamesgalway/teacher-baopu/main/examples/haydn-serenade.mid)

模型显示名见各家官方文档。[OpenAI 模型](https://learn.chatgpt.com/docs/models#recommended-models)、[Antigravity 模型](https://antigravity.google/docs/models/)、[Claude 模型](https://platform.claude.com/docs/en/models/overview)。

## 安装

1. 在工作项目根目录克隆本仓库到 `.agents/skills/score-pdf-to-text`。也可以下载 ZIP，把解压后的仓库目录改名为 `score-pdf-to-text`，再放进 `.agents/skills/`。Codex 和 Antigravity 都能在这个位置发现技能。[Codex 技能文档](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)、[Antigravity 技能文档](https://antigravity.google/docs/skills/)。

   ```sh
   git clone https://github.com/jamesgalway/teacher-baopu.git .agents/skills/score-pdf-to-text
   ```

2. 在技能目录安装 Python 3.12 依赖。Windows 已验证，命令中的 `python` 可替换为 `py -3.12`。

   ```sh
   python -m pip install -r requirements.txt
   ```

3. 在客户端打开含原谱的工作项目，可以说「用谱子识别技能，从这份 PDF 读取长笛独奏第 1 到 16 小节，核对后给我试听 MIDI 和读屏文字」。原谱由使用者提供。

## 怎样识谱

1. **第一遍使用 Mode A。** 脚本给原谱加彩色五线标尺并按小节切图。模型结合整页图和切片逐音读取，写出结构化 JSON。
2. **二审使用 Mode B。** 对扫描谱或密集段落，可另跑带符头标注的切图，再用 `audit_score_geometry.py` 把几何结果和初稿逐小节比较。报告会列出分歧、缺失数据、行首及指定的疑似 `Tutti` 小节，由模型对照原谱裁定。脚本只读并打印报告。
3. **导出和试听。** 本地生成 MIDI、MusicXML 和三个中文读屏版本，包括长笛音区版、数字简洁版和盲文标准音组版。Windows 提供后台 MIDI 播放脚本。读屏文本采用盲文报谱的音组省写规则。

细节和命令在 [SKILL.md](SKILL.md)。如需先确认本地导出是否可用，可运行这个原创两小节示例。

```sh
python -X utf8 scripts/build_verified_score.py examples/two-measures.json --out-dir tmp/demo --prefix demo --instrument flute --register-shift -1
```

切图、几何复核和导出脚本在本地运行。模型看谱由你选用的客户端处理，请按该客户端的数据设置使用你有权处理的乐谱。

## 许可证

本仓库采用 [GNU AGPL v3](LICENSE)。PDF 渲染依赖 PyMuPDF，该依赖由上游按 AGPL v3 或商业许可提供。[PyMuPDF 许可说明](https://pymupdf.io/licensing)。
