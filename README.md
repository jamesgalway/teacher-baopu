# 给视障者的抱朴老师

**Teacher Baopu for Blind and Low-Vision Musicians**

识别五线谱、简谱 PDF 和照片，先做 MusicXML 与纯演奏 MP3 核对版，按需再制作读屏谱和抱朴材料。面向视障音乐学习者，当前主要验证了**长笛等单旋律独奏分谱**。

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

## 识谱和复核

1. 说明乐器、谱种和所需声部。先看整页，五线谱用彩色标尺，简谱按行读取。照片有阴影、透视变形时可用 scripts/photo_page.py 生成副本，保留原图核对。页面弯曲和遮挡仍需人工检查。
2. 单旋律五线谱执行几何二审。所有谱种都要独立复核演奏记号，核对方向、起止音、作用范围和所属声部。详见[复核规则](references/performance-marks.md)和[图例索引](references/mark-atlas/index.tsv)。14 类、29 张图收录 892 个参考字形，仅供查阅，不能自动判定所有奏法。
3. 核对拍数并回读 MusicXML，检查原谱记号是否在导出过程中丢失。常规识谱交付 MusicXML 和纯演奏 MP3。复杂变拍、同谱表多声部、民族乐器技法和装饰音需要单独处理并核对，不能只依赖通用导出器。
4. 另有需求时使用核验稿生成读屏材料或按[抱朴流程](references/baopu-audio.md)制作慢练音频。仓库提供慢练制作规则，未打包语音服务、个人配置或标准原件。

## 试运行

在技能目录执行。双文件导出还需要系统 PATH 中的 FluidSynth、FFmpeg 和有权使用的 General MIDI 音色库。将 bank.sf2 换成实际文件路径。

```sh
python -X utf8 scripts/review_pair.py examples/two-measures.json output/demo --sf bank.sf2 --program 73
```

只测试原有 MusicXML、MIDI 和读屏文本导出可运行下面的命令，无需安装上述音频工具。

```sh
python -X utf8 scripts/build_verified_score.py examples/two-measures.json --out-dir tmp/demo --prefix demo --instrument flute --register-shift -1
```

切图、几何复核和导出脚本在本地运行。模型看谱由你选用的客户端处理，请按该客户端的数据设置使用你有权处理的乐谱。

## 许可证

本仓库采用 [GNU AGPL v3](LICENSE)。PDF 渲染依赖 PyMuPDF，该依赖由上游按 AGPL v3 或商业许可提供。[PyMuPDF 许可说明](https://pymupdf.io/licensing)。
