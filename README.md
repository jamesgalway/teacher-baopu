# 给视障者的抱朴老师

**Teacher Baopu for Blind and Low-Vision Musicians**

识别五线谱、简谱 PDF 和照片，先做 MusicXML 和 MIDI 核对版，按需制作读屏谱和抱朴材料。面向视障音乐学习者，主要实测样谱是长笛独奏分谱。

## 实测环境与使用范围

以下是群测已跑通的两套参考配置。

| 客户端 | 实测模型与设置 |
| --- | --- |
| OpenAI Codex | GPT-6.2 Sol，推理强度「高」 |
| Google Antigravity | Gemini 4 Neon High |

欢迎试用更高档位或其他模型。用同一份原谱核对 MusicXML，达到同等准确度后，欢迎补进实测名单。反馈请注明客户端、模型、推理档位、曲目和出错小节。

长笛实测包含海顿《小夜曲》全曲和莫扎特 K.313 第一乐章独奏第 1 至 32 小节。钢琴已有车尔尼 Op.599 第 10 条和第 51 条通过试听核对。

以上结果限于实际测试的曲目、版次和验证方式。其他钢琴谱、合唱、手写谱及教材拍照件继续按原谱逐份验证。

[海顿《小夜曲》长笛版全曲实测](examples/haydn-serenade-test.md)

- [打开全曲读屏文字谱](examples/haydn-serenade-reader.txt)
- [打开全曲试听 MIDI](examples/haydn-serenade.mid)

## 安装

1. 解压后将整个 score-pdf-to-text 文件夹放进客户端的技能目录，保留子目录结构。

2. 在技能目录安装 Python 3.12 依赖。Windows 已验证，命令中的 `python` 可替换为 `py -3.12`。

   ```sh
   python -m pip install -r requirements.txt
   ```

3. 在客户端打开含原谱的工作项目，可以说「用谱子识别技能，从这份 PDF 读取长笛独奏第 1 到 16 小节，核对后给我 MusicXML 和 MIDI」。原谱由使用者提供。

4. 如需手机试听 MP3，另行安装 FluidSynth、FFmpeg，准备可用且有权使用的 SoundFont 音色库。这三项只用于渲染和编码 MP3。导出 MusicXML 和 MIDI 使用前述 Python 依赖。

## 识谱和复核

1. 说明乐器、谱种和所需声部。先看整页，五线谱用彩色标尺，简谱按行读取。照片有阴影、透视变形时可用 scripts/photo_page.py 生成副本，保留原图核对。页面弯曲和遮挡仍需人工检查。
2. 单旋律五线谱执行几何二审。所有谱种都要独立复核演奏记号，核对方向、起止音、作用范围和所属声部。详见[复核规则](references/performance-marks.md)和[图例索引](references/mark-atlas/index.tsv)。14 类、29 张图收录 892 个参考字形，仅供查阅，不能自动判定所有奏法。
3. 核对拍数并回读 MusicXML，检查原谱记号是否在导出过程中丢失。常规识谱交付 MusicXML 和 MIDI。复杂变拍、同谱表多声部、民族乐器技法和装饰音需要单独处理并核对，不能只依赖通用导出器。
4. 另有需求时使用核验稿生成读屏材料或按[抱朴流程](references/baopu-audio.md)制作慢练音频。仓库提供慢练制作规则，未打包语音服务、个人配置或标准原件。

## V3.1 识谱引擎

### 导出、确认和复用

常规交付统一使用 `scripts/score_pair.py`。新谱用 `build`，单独复查 MusicXML 用 `check`，确认后用 `approve` 归档，下次用 `reuse`。`build_verified_score.py` 由 `score_pair.py` 调用，负责内部拍数校验和格式转换。

**手机试听用 MP3。** 手机的常用播放器可能无法直接播放 MIDI。需要发到手机试听时，用 FluidSynth 和可用的 SoundFont 将已核对的 MIDI 渲染成 WAV，再用 FFmpeg 编码为 MP3。保留同版 MIDI 供校对，从生成的 MP3 听查开头、结尾和反复段落后再发给同学。

以下示例在技能目录运行，实际文件用曲目项目的绝对路径。每个输出前缀须未占用。按声部设置通用 MIDI 音色编号，长笛 73，钢琴 0。确认速度与调性，缺失时说明采用的值。各声部可单独写 program。保留原谱反复，试听展开简单反复。

```sh
python -X utf8 scripts/score_pair.py build examples/two-measures.json output/demo --program 73
python -X utf8 scripts/score_pair.py check output/demo.musicxml
```

build 也接受未压缩的分部式 MusicXML，原样保留 XML。按谱面核对小节、声部、音高、时值、移调、歌词、反复和符号。听查 MIDI 的起音、休止、装饰音、延音和展开顺序。结构通过不能证明识谱或西贝柳斯实机导入通过。复杂变拍、多声部同谱表、单独和弦音的延音、滑音及特殊指法需直接在 MusicXML 保留，不能删掉字段求通过。特殊奏法或直接从 XML 导出的装饰音可能无法完整回放，应说明差异。

最高优先级是写入 MusicXML 后与原谱一致。JSON 路径逐事件回读音高、时值、符号与声部。原生 MusicXML 保留原字节并做结构检查。还须由读谱者按原图独立复核，不能仅凭程序通过或 MIDI 听起来正确就确认。任何待核记号先定位修正。内部保存原件、校订稿、定位表和确认过的两份输出，给使用者只发所需交付物。版本目录按曲目、版次、乐器、声部、范围和修订号命名。

每个声部每行在 locations.json 写一条记录，bars 使用 XML 内的小节号。每个分谱小节恰好覆盖一次，同一谱表内多声部在 voice 和 marks 中逐声部记录，跨行写明续接位置。按原图、校订稿和 MusicXML 三方核完才填 reviewed 为 true。只有使用者或复核人确认后才执行 approve。示例的原件路径、位置和核对结论须替换成实际资料。--draft 与 --program 沿用 build 参数。原件与批注只留在本地版本库，切勿加入技能包。

```json
[{"part":"P1","page":1,"system":1,"voice":"长笛独奏","bars":[1,2],"marks":"第2小节第二拍升发，第三拍还原发","reviewed":true}]
```

```sh
python -X utf8 scripts/score_pair.py approve output/demo library/demo-flute-1-2-v1 --original input.pdf --draft examples/two-measures.json --map locations.json --program 73
python -X utf8 scripts/score_pair.py reuse library/demo-flute-1-2-v1 output/copy
```

## 抱朴引擎

只在请求抱朴或个人偏好指定时读取 [抱朴流程](references/baopu-audio.md) 及 RULES.md 的报谱部分。从核验谱提取记号，用同版 MIDI 生成示范。长笛分辨连吐、气口和音区。古筝分左右手与按滑先后。钢琴区分双手、和弦和踏板。合唱按段落和声部。专项口述仍在试验，按本次需求调整。对外分享包不含配音服务、个人设置或语音密钥。


## 许可证

本版本的技能代码和文档按 [GNU AGPL v3](LICENSE) 发布，版权归张振宇（jamesgalway）及各自贡献者。第三方资料沿用各自的许可和署名。PDF 渲染依赖 PyMuPDF，该依赖由上游按 AGPL v3 或商业许可提供。[PyMuPDF 许可说明](https://pymupdf.io/licensing)。
