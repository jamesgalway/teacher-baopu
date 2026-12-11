#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V2 Accessible Chinese Score Reader Text Generator (Braille Music Theory Aligned).

Key music-theory & Braille-music alignments:
1. Two register naming modes:
   - "register" (default for single-line flute/vocal): 低音/中音/高音 (supports --register-shift, e.g. -1 for flute C5=中音).
   - "braille" (standard universal 1-7 octave marks, C4=4组, ideal for piano & Braille-trained musicians).
2. Strict International Braille Music Octave-Mark Omission & Re-Anchor Rules:
   - Start of piece, after any rest, and (by default) start of each measure -> ALWAYS state octave/register mark.
   - 1st–3rd (unison, 2nd, 3rd): OMIT octave mark even across an octave boundary (e.g. D5-C5-B4-C5 flows uninterrupted).
   - 4th–5th: OMIT within the same octave; MUST STATE if crossing into a different octave.
   - 6th and larger (>= 6th): ALWAYS RE-STATE octave/register mark even within the SAME octave!
3. Full musical skeleton coverage in compact mode:
   - Key signature at start & mid-piece key/meter changes.
   - Unslashed appoggiatura ("长倚音") vs slashed acciaccatura ("短倚音").
   - Trills ("颤音"), tuplets ("三连音"), fermata ("延长").
   - Ties ("延音连线", preserved across barlines) distinguished from slurs ("连线").
   - Repeats, voltas (1房子/2房子), and multi-measure rests ("休止N小节").
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET


DIATONIC_STEPS = ["C", "D", "E", "F", "G", "A", "B"]

PITCH_DEGREES = {"C": "1", "D": "2", "E": "3", "F": "4", "G": "5", "A": "6", "B": "7"}
PITCH_SOLFEGE = {"C": "哆", "D": "来", "E": "咪", "F": "发", "G": "梭", "A": "拉", "B": "西"}

ALTER_WORDS = {-2: "重降", -1: "降", 0: "", 1: "升", 2: "重升"}

OCTAVE_WORDS_REGISTER = {
    0: "超低音",
    1: "倍低音",
    2: "低低音",
    3: "低音",
    4: "中音",
    5: "高音",
    6: "倍高音",
    7: "超高音",
    8: "超高音",
}

DURATION_WORDS = {
    "breve": "二全",
    "whole": "全",
    "half": "二分",
    "quarter": "四分",
    "eighth": "八分",
    "16th": "十六分",
    "32nd": "三十二分",
    "64th": "六十四分",
}


def strip_ns(root: ET.Element) -> None:
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.rsplit("}", 1)[1]


def child_text(parent: Optional[ET.Element], tag: str, default: str = "") -> str:
    if parent is None:
        return default
    c = parent.find(tag)
    return c.text.strip() if (c is not None and c.text) else default


def format_octave_label(octave: int, mode: str, register_shift: int) -> str:
    if mode == "braille":
        if 1 <= octave <= 7:
            return f"{octave}组"
        if octave <= 0:
            return "低于1组"
        return f"{octave}组"
    shifted = octave + register_shift
    return OCTAVE_WORDS_REGISTER.get(shifted, "超高音" if shifted > 8 else "超低音")


def diatonic_pos(step: str, octave: int) -> int:
    return octave * 7 + DIATONIC_STEPS.index(step)


def needs_braille_octave_mark(
    prev_step_oct: Optional[Tuple[str, int]],
    curr_step_oct: Tuple[str, int],
    force_anchor: bool = False,
) -> bool:
    """
    International Braille Music octave-mark rule:
    - force_anchor or prev is None -> True
    - interval 1..3 -> False (even across octave boundary)
    - interval 4..5 -> True only if octave changed
    - interval >= 6 -> ALWAYS True (even within the same octave!)
    """
    if force_anchor or prev_step_oct is None:
        return True
    p_step, p_oct = prev_step_oct
    c_step, c_oct = curr_step_oct
    degree = abs(diatonic_pos(c_step, c_oct) - diatonic_pos(p_step, p_oct)) + 1
    if degree <= 3:
        return False
    if degree in (4, 5):
        return c_oct != p_oct
    return True


def duration_word(note: ET.Element) -> str:
    t = child_text(note, "type")
    base = DURATION_WORDS.get(t, f"未知时值{t}" if t else "")
    dots = len(note.findall("dot"))
    if dots == 1:
        return f"附点{base}"
    if dots == 2:
        return f"双附点{base}"
    return base


def key_sig_word(fifths: int) -> str:
    if fifths == 0:
        return "无升降号"
    if fifths > 0:
        return f"{fifths}升号"
    return f"{abs(fifths)}降号"


def extract_pitch(note: ET.Element, pitch_style: str) -> Tuple[str, int, str]:
    p = note.find("pitch")
    if p is None:
        return "C", 4, "未知"
    step = child_text(p, "step", "C").upper()
    octave = int(child_text(p, "octave", "4"))
    try:
        alter = int(float(child_text(p, "alter", "0")))
    except ValueError:
        alter = 0
    mapping = PITCH_SOLFEGE if pitch_style == "solfege" else PITCH_DEGREES
    deg = mapping.get(step, step)
    acc = ALTER_WORDS.get(alter, "")
    return step, octave, f"{acc}{deg}"


def note_flags(note: ET.Element) -> Dict[str, object]:
    grace_el = note.find("grace")
    grace_kind = None
    if grace_el is not None:
        slash = grace_el.attrib.get("slash", "no")
        grace_kind = "acciaccatura" if slash == "yes" else "appoggiatura"

    tie_start = any(t.attrib.get("type") == "start" for t in note.findall("tie"))
    tie_stop = any(t.attrib.get("type") == "stop" for t in note.findall("tie"))

    slur_start = False
    slur_stop = False
    trill = False
    fermata = False
    tuplet_start = False
    tuplet_stop = False

    notations = note.find("notations")
    if notations is not None:
        for sl in notations.findall("slur"):
            st = sl.attrib.get("type")
            if st == "start":
                slur_start = True
            elif st == "stop":
                slur_stop = True
        if notations.find(".//trill-mark") is not None:
            trill = True
        if notations.find("fermata") is not None:
            fermata = True
        for tup in notations.findall("tuplet"):
            tt = tup.attrib.get("type")
            if tt == "start":
                tuplet_start = True
            elif tt == "stop":
                tuplet_stop = True

    tm = note.find("time-modification")
    tuplet_actual = child_text(tm, "actual-notes") if tm is not None else ""

    return {
        "grace": grace_kind,
        "tie_start": tie_start,
        "tie_stop": tie_stop,
        "slur_start": slur_start,
        "slur_stop": slur_stop,
        "trill": trill,
        "fermata": fermata,
        "tuplet_start": tuplet_start,
        "tuplet_stop": tuplet_stop,
        "tuplet_actual": tuplet_actual,
    }


def flush_group(group: Optional[Dict], words: List[str]) -> None:
    if not group:
        return
    reg = group["oct_prefix"]
    dur = group["duration"]
    tup = group["tuplet_prefix"]
    link = "连线" if (group["slurred"] and len(group["pitches"]) > 1) else ""
    body = "".join(group["pitches"])
    suffix = group["suffix"]
    words.append(f"{reg}{dur}{tup}音符{link}{body}{suffix}")


def convert_musicxml_v2(
    root: ET.Element,
    *,
    register_mode: str = "register",
    register_shift: int = -1,
    pitch_style: str = "solfege",
    anchor_each_measure: bool = True,
    part_index: int = 1,
) -> str:
    strip_ns(root)
    parts = root.findall("part")
    if not parts:
        return ""
    part = parts[max(0, min(len(parts) - 1, part_index - 1))]

    lines: List[str] = []
    prev_step_oct: Optional[Tuple[str, int]] = None
    slur_depth = 0
    last_fifths: Optional[int] = None
    last_meter: Optional[Tuple[str, str]] = None

    for m_idx, measure in enumerate(part.findall("measure"), start=1):
        m_num = measure.attrib.get("number") or str(m_idx)
        words: List[str] = []

        # Repeat / barline markers at left barline
        for bl in measure.findall("barline"):
            loc = bl.attrib.get("location", "right")
            if loc == "left":
                rep = bl.find("repeat")
                if rep is not None and rep.attrib.get("direction") == "forward":
                    words.append("反复开始")
                end = bl.find("ending")
                if end is not None and end.attrib.get("type") == "start":
                    words.append(f"{end.attrib.get('number', '')}房子")

        # Key signature and time signature (at start or whenever changed mid-piece)
        attrs = measure.find("attributes")
        if attrs is not None:
            key_el = attrs.find("key")
            if key_el is not None:
                ft = child_text(key_el, "fifths")
                if ft:
                    fifths = int(ft)
                    if m_idx == 1 or fifths != last_fifths:
                        words.append(f"调号{key_sig_word(fifths)}")
                        last_fifths = fifths
            time_el = attrs.find("time")
            if time_el is not None:
                b = child_text(time_el, "beats")
                bt = child_text(time_el, "beat-type")
                if b and bt and (m_idx == 1 or (b, bt) != last_meter):
                    words.append(f"拍号{b}/{bt}")
                    last_meter = (b, bt)
            mr = attrs.find(".//multiple-rest")
            if mr is not None and mr.text and mr.text.strip().isdigit():
                words.append(f"休止{mr.text.strip()}小节")

        group: Optional[Dict] = None
        measure_first_pitched = True

        for note in measure.findall("note"):
            flags = note_flags(note)
            is_rest = note.find("rest") is not None

            if is_rest:
                flush_group(group, words)
                group = None
                rest_el = note.find("rest")
                if rest_el is not None and rest_el.attrib.get("measure") == "yes" and not child_text(note, "type"):
                    words.append("全休止符")
                else:
                    words.append(f"{duration_word(note)}休止符")
                # Braille music rule: after a rest, the next note MUST state its octave mark!
                prev_step_oct = None
                continue

            step, octave, pitch_tok = extract_pitch(note, pitch_style=pitch_style)
            curr_step_oct = (step, octave)

            # Grace note (appoggiatura vs acciaccatura)
            if flags["grace"]:
                flush_group(group, words)
                group = None
                need_oct = needs_braille_octave_mark(
                    prev_step_oct, curr_step_oct, force_anchor=(anchor_each_measure and measure_first_pitched)
                )
                oct_str = format_octave_label(octave, register_mode, register_shift) if need_oct else ""
                g_label = "长倚音" if flags["grace"] == "appoggiatura" else "短倚音"
                words.append(f"{g_label}{oct_str}{pitch_tok}")
                prev_step_oct = curr_step_oct
                measure_first_pitched = False
                continue

            need_oct = needs_braille_octave_mark(
                prev_step_oct, curr_step_oct, force_anchor=(anchor_each_measure and measure_first_pitched)
            )
            oct_str = format_octave_label(octave, register_mode, register_shift) if need_oct else ""
            dur_str = duration_word(note)

            tuplet_prefix = ""
            if flags["tuplet_actual"] == "3":
                tuplet_prefix = "三连"
            elif flags["tuplet_actual"]:
                tuplet_prefix = f"{flags['tuplet_actual']}连"

            is_slurred = slur_depth > 0 or bool(flags["slur_start"]) or bool(flags["slur_stop"])
            special_suffix = ""
            if flags["trill"]:
                special_suffix += "颤音"
            if flags["fermata"]:
                special_suffix += "延长"
            if flags["tie_start"]:
                special_suffix += "延音连线"

            # Decide whether to merge with current group or start a new one:
            # NEVER merge across an explicit octave re-anchor (e.g. >=6th leap or 4th/5th octave crossing),
            # NEVER merge into/out of a note carrying trill/fermata/tie_start so each marking attaches cleanly!
            can_merge = (
                group is not None
                and not need_oct
                and not special_suffix
                and not group["suffix"]
                and group["duration"] == dur_str
                and group["tuplet_prefix"] == tuplet_prefix
                and group["slurred"] == is_slurred
            )

            if can_merge:
                group["pitches"].append(pitch_tok)
            else:
                flush_group(group, words)
                group = {
                    "oct_prefix": oct_str,
                    "duration": dur_str,
                    "tuplet_prefix": tuplet_prefix,
                    "slurred": is_slurred,
                    "pitches": [pitch_tok],
                    "suffix": special_suffix,
                }
                if special_suffix:
                    flush_group(group, words)
                    group = None

            if flags["slur_start"]:
                slur_depth += 1
            if flags["slur_stop"] and slur_depth > 0:
                slur_depth -= 1

            prev_step_oct = curr_step_oct
            measure_first_pitched = False

        flush_group(group, words)

        # Right barline repeat marker
        for bl in measure.findall("barline"):
            loc = bl.attrib.get("location", "right")
            if loc == "right":
                rep = bl.find("repeat")
                if rep is not None and rep.attrib.get("direction") == "backward":
                    words.append("反复结束")

        lines.append(f"第{m_num}小节 {' '.join(words)} 过小节")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Braille-aligned Chinese score reader text converter (V2)")
    parser.add_argument("input_xml", type=Path, help="Input MusicXML file")
    parser.add_argument("--out", type=Path, required=True, help="Output .txt path")
    parser.add_argument("--register-mode", choices=["register", "braille"], default="register")
    parser.add_argument("--register-shift", type=int, default=-1)
    parser.add_argument("--pitch-style", choices=["number", "solfege"], default="solfege")
    parser.add_argument("--no-measure-anchor", action="store_true")
    args = parser.parse_args()

    root = ET.fromstring(args.input_xml.read_bytes())
    text = convert_musicxml_v2(
        root,
        register_mode=args.register_mode,
        register_shift=args.register_shift,
        pitch_style=args.pitch_style,
        anchor_each_measure=not args.no_measure_anchor,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"Wrote V2 reader text ({args.register_mode}/{args.pitch_style}): {args.out}")


if __name__ == "__main__":
    main()
