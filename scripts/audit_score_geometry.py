#!/usr/bin/env python3
"""Compare a single-part transcription against an annotated V2 manifest without writing files."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path, PureWindowsPath


PITCH = re.compile(r"([A-Ga-g])(##|bb|#|b|n|\u266e)?(-?\d+)")
SPAN = re.compile(r"([1-9]\d*):([1-9]\d*):([1-9]\d*)-([1-9]\d*)")
REST_ALIASES = {"sixteenth": "16th", "thirty-second": "32nd", "thirtysecond": "32nd"}


def pitch_parts(value: str) -> tuple[str, str]:
    pitch = PITCH.fullmatch(value.strip())
    if pitch is None:
        raise ValueError(f"无法识别音高 {value!r}")
    step, accidental, octave = pitch.groups()
    return f"{step.upper()}{int(octave)}", "n" if accidental == "\u266e" else (accidental or "")


def expand_spans(spans: list[str]) -> list[tuple[int, int, int]]:
    addresses = []
    for span in spans:
        match = SPAN.fullmatch(span)
        if match is None:
            raise ValueError(f"范围 {span!r} 应为 页:谱行:起始小节-末尾小节")
        page, system, start, end = map(int, match.groups())
        if start > end:
            raise ValueError(f"范围 {span!r} 的起始小节晚于末尾小节")
        addresses.extend((page, system, bar) for bar in range(start, end + 1))
    if addresses != sorted(set(addresses)):
        raise ValueError("切片范围重叠或顺序错误。请按原谱的页、行、小节顺序指定。")
    return addresses


def tutti_numbers(values: list[str]) -> set[str]:
    numbers = set()
    for value in values:
        match = re.fullmatch(r"(\d+)-(\d+)", value)
        if match:
            start, end = map(int, match.groups())
            if start > end:
                raise ValueError(f"Tutti 范围 {value!r} 的起始小节晚于末尾小节")
            numbers.update(str(number) for number in range(start, end + 1))
        else:
            numbers.add(value)
    return numbers


def index_manifest(manifest: dict, directory: Path) -> tuple[dict, dict]:
    if manifest.get("annotate_heads") is not True:
        raise ValueError("需要 Mode B 生成的 manifest.json（运行切图时加 --annotate-heads）。")
    bars = {}
    overviews = {}
    for page in manifest["pages"]:
        number = page["page"]
        overviews[number] = directory / PureWindowsPath(page["overview"]).name
        for staff in page["staves"]:
            for chunk in staff["chunks"]:
                first, last = chunk["bar_range"]
                image = directory / PureWindowsPath(chunk["file"]).name
                local_bars = {}
                for entry in chunk.get("detected_bars_heads", []):
                    local = entry["local_bar"]
                    if not 1 <= local <= last - first + 1 or local in local_bars:
                        raise ValueError(f"{image.name} 的小节位置重复或超出范围")
                    local_bars[local] = entry.get("heads")
                for bar in range(first, last + 1):
                    address = number, staff["system"], bar
                    if address in bars:
                        raise ValueError(f"几何数据中有重复的小节位置 {address}")
                    bars[address] = (image, local_bars.get(bar - first + 1))
    return bars, overviews


def compare_symbols(events: list[dict], heads: list[dict]) -> list[str]:
    heads = sorted(heads, key=lambda symbol: symbol["cx"])
    written = [(pitch_parts(event["pitch"]), bool(event.get("grace")))
               for event in events if not event.get("rest")]
    detected = [(pitch_parts(head["pitch"])[0], head.get("acc_hint"), head["kind"] == "small")
                for head in heads if head["kind"] != "rest"]
    reasons = []
    if len(written) != len(detected):
        reasons.append(f"音头总数不同（JSON {len(written)}，几何 {len(detected)}，含小音头）")
    written_graces = [pitch for (pitch, _), grace in written if grace]
    detected_graces = [pitch for pitch, _, grace in detected if grace]
    if written_graces != detected_graces:
        reasons.append(f"小倚音不同（JSON {' '.join(written_graces) or '无'}，几何 {' '.join(detected_graces) or '无'}）")

    written_order = [(pitch, grace) for (pitch, _), grace in written]
    detected_order = [(pitch, grace) for pitch, _, grace in detected]
    if written_order != detected_order:
        written_main = [pitch for pitch, grace in written_order if not grace]
        detected_main = [pitch for pitch, grace in detected_order if not grace]
        if written_main != detected_main:
            reasons.append(f"普通音序不同（JSON {' '.join(written_main) or '无'}，几何 {' '.join(detected_main) or '无'}）")
        elif written_graces == detected_graces:
            reasons.append("小倚音与普通音的相对位置不同")
    else:
        for index, (((pitch, explicit), _), (_, hint, _)) in enumerate(zip(written, detected), 1):
            if hint == "?":
                reasons.append(f"第 {index} 个音头 {pitch} 前的升降框需辨认")
            elif hint and explicit != hint:
                reasons.append(f"第 {index} 个音头 {pitch} 前的升降号不同（JSON {explicit or '无'}，几何 {hint}）")

    written_rests = [event["type"].strip().lower() for event in events if event.get("rest")]
    written_rests = [REST_ALIASES.get(rest, rest) for rest in written_rests]
    detected_rests = [head.get("rest_type", "?") for head in heads if head["kind"] == "rest"]
    if written_rests != detected_rests:
        reasons.append(f"休止符不同（JSON {' '.join(written_rests) or '无'}，几何 {' '.join(detected_rests) or '无'}）")
    return reasons


def audit(score: dict, manifest: dict, directory: Path, spans: list[str], tutti: list[str]) -> dict:
    bars, overviews = index_manifest(manifest, directory)
    addresses = expand_spans(spans)
    measures = score["measures"]
    if len(measures) != len(addresses) or not measures:
        raise ValueError(f"JSON 有 {len(measures)} 个小节，所选切片有 {len(addresses)} 个位置。请先核对页和行。")
    cue_bars = tutti_numbers(tutti)
    if cue_bars - {str(measure["number"]) for measure in measures}:
        raise ValueError("--tutti 中包含当前 JSON 没有的小节号。")

    review = []
    for measure, address in zip(measures, addresses):
        number = measure["number"]
        page, system, bar = address
        image, heads = bars.get(address, (None, None))
        overview = overviews.get(page)
        events = measure["events"]
        suspected_tutti = str(number) in cue_bars or measure.get("tutti") is True
        reasons = []
        if bar == 1:
            reasons.append("新谱行首小节，核对总览图和前四个音")
        if suspected_tutti:
            reasons.append("总览已标记疑似 Tutti，核对独奏和乐队提示音")
        if overview is None or not overview.is_file():
            reasons.append("缺少整页总览图")
        if image is None or not image.is_file():
            reasons.append("缺少该小节的切片")
        if heads is None:
            reasons.append("缺少几何数据")
        elif not heads:
            reasons.append("几何未检出符号，核对全休止或漏检")
        elif not (suspected_tutti and len(events) == 1 and events[0].get("rest") and events[0].get("type") == "whole"):
            reasons.extend(compare_symbols(events, heads))
        if reasons:
            review.append({"measure": number, "page": page, "system": system, "bar": bar,
                           "overview": overview.name if overview else None,
                           "slice": image.name if image else None, "reasons": reasons})
    return {"total": len(measures), "matched": len(measures) - len(review), "review": review}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("score", type=Path, help="已录入的乐谱 JSON")
    parser.add_argument("manifest", type=Path, help="带几何定位的 manifest.json")
    parser.add_argument("--span", nargs="+", required=True, help="按总览核对的页:谱行:起始小节-末尾小节")
    parser.add_argument("--tutti", nargs="*", default=[], help="总览中疑似 Tutti 的 JSON 小节号或范围")
    parser.add_argument("--json", action="store_true", help="把复核报告以 JSON 打印到标准输出")
    args = parser.parse_args()

    try:
        score = json.loads(args.score.read_text(encoding="utf-8-sig"))
        manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
        report = audit(score, manifest, args.manifest.parent, args.span, args.tutti)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"无法完成复核：{error}")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(f"共 {report['total']} 小节，{report['matched']} 小节未发现分歧，{len(report['review'])} 小节待复核。")
    for item in report["review"]:
        location = f"第 {item['page']} 页，谱行 {item['system']}，行内第 {item['bar']} 小节"
        images = f"{item['slice'] or '无切片'} / {item['overview'] or '无总览'}"
        print(f"第 {item['measure']} 小节（{location}，{images}）：{'；'.join(item['reasons'])}。")


if __name__ == "__main__":
    main()
