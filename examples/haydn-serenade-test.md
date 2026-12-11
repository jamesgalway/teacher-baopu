# 海顿《小夜曲》长笛版全曲实测

**听音结果：维护者试听全曲后确认音符全部正确。** 反复也回看了原谱，播放顺序是前段、前段、后段、后段。这个结果只针对本次使用的长笛分谱和试听文件。

## 读谱与试听

- 纯文本一行一小节，标出音区、时值、倚音和反复位置。[打开全曲读屏文字谱](https://raw.githubusercontent.com/jamesgalway/teacher-baopu/main/examples/haydn-serenade-reader.txt)
- MIDI 已按谱面展开两段反复，用支持 MIDI 的播放器打开即可听。[下载全曲试听 MIDI](https://raw.githubusercontent.com/jamesgalway/teacher-baopu/main/examples/haydn-serenade.mid)

## 测试材料

选用常称海顿《小夜曲》的长笛独奏谱，原谱署名 Roman Hoffstetter，作品为 Op. 3 No. 5 第二乐章《Serenade》。测试版本为 C 大调、4/4 拍，四分音符每分钟 92 拍。在曲谱站内搜索 `Serenade Hoffstetter` 可找到该版。[flutetunes 曲谱站](https://www.flutetunes.com/)

## 测试经过

1. 用 Codex 从原始 PDF 重新识别全曲。先用 Mode A 干净标尺切图，再逐小节录入长笛声部。本次识别未读取既有转录或 MIDI。
2. 核对开头和后段的弱起、两段的反复线，以及临时升降号、休止符和装饰音。按谱面两段各反复一次。
3. 导出长笛试听 MIDI 并在 Windows 后台播放。反复展开后共有 576 个四分音符拍，折合 144 个 4/4 小节，全曲约 6 分 16 秒。

复现时，在 [安装技能](../README.md#安装) 后提供自己的该版原谱，并要求按谱面反复线生成试听 MIDI。例如：

> 用抱朴老师重新识别这份《小夜曲》长笛独奏 PDF。按原谱演奏两段反复，导出全曲试听 MIDI。

中文报谱与试听 MIDI 由本项目生成。历史作品为 1777 年出版的四重奏第二乐章。[作品与历史谱本](https://imslp.org/wiki/String_Quartet_in_F_major,_Hob.III:17_(Haydn,_Joseph))
