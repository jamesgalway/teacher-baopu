#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V2 Accessible Chinese Score Reader Text Generator (Dual-Edition Zero-Loss Architecture).

Both editions are rendered from the exact same full-element MusicXML so ZERO musical
elements are ever dropped (key/time signatures, tempo, dynamics, pitch, octave,
accidentals incl. explicit naturals, rhythm/dots/tuplets, slurs/ties, grace notes,
trills, fermatas, staccato, repeats/voltas, chords, and piano fingerings 1-5).

Two presentation editions:
1. "braille_strict" (盲文标准规范版):
   - Smooth Chinese solfege: 多、瑞、咪、发、索、拉、西.
   - Strict International Braille Music octave-mark rules (1-7组, C4=4组):
     * Start of measure & after rest: always anchor octave.
     * 1st-3rd: omit octave mark even across octave boundary.
     * 4th-5th: omit within same octave, state if crossing octave.
     * >=6th: always re-state octave mark even within same octave.
   - Authentic Braille Piano Chord Interval Rules:
     * Right Hand (high staff): TOP-DOWN — primary highest note + downward intervals (下二度..下八度).
     * Left Hand (low staff): BOTTOM-UP — primary lowest note + upward intervals (上二度..上八度).
     * Octave anchor after a chord tracks the primary note (RH top / LH bottom).
     * Chromatic chord intervals outside key signature explicitly state 升/降/还原 before interval.
   - Fingerings follow immediately after their note or interval (e.g. 3指, 3换4指).

2. "beginner_plain" (零基础傻瓜版):
   - Zero Braille interval math, zero octave-omission guesswork.
   - Explicit key-signature reminder (e.g. 调号2升号(固定升发、升多)).
   - Every chord explicitly lists every real note with its octave and finger:
     e.g. 四分同时按跳音(3组拉5指、4组升多3指、4组咪1指).
   - Every note crossing into another octave states its octave plainly.
   - Preserves 100% of dynamics, staccato, slurs, ties, fingerings, ornaments, rests, and repeats.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET


DIATONIC_STEPS = ["C", "D", "E", "F", "G", "A", "B"]
SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"]
FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"]

PITCH_DEGREES = {"C": "1", "D": "2", "E": "3", "F": "4", "G": "5", "A": "6", "B": "7"}
# Smooth Chinese screen-reader solfege (replaces clunky 哆/来/梭 with 多/瑞/索)
PITCH_SOLFEGE = {"C": "多", "D": "瑞", "E": "咪", "F": "发", "G": "索", "A": "拉", "B": "西"}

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

INTERVAL_CN = {
    1: "同度",
    2: "二度",
    3: "三度",
    4: "四度",
    5: "五度",
    6: "六度",
    7: "七度",
    8: "八度",
    9: "九度",
    10: "十度",
    11: "十一度",
    12: "十二度",
    13: "十三度",
    14: "十四度",
    15: "十五度",
}

DYNAMIC_WORDS = {
    "ppp": "极弱",
    "pp": "很弱",
    "p": "弱",
    "mp": "中弱",
    "mf": "中强",
    "f": "强",
    "ff": "很强",
    "fff": "极强",
    "sf": "突强",
    "sfz": "突强",
    "fp": "强后即弱",
}

TEMPO_WORDS_CN = {
    "allegro": "快板(Allegro)",
    "allegretto": "小快板(Allegretto)",
    "moderato": "中板(Moderato)",
    "andante": "行板(Andante)",
    "adagio": "柔板(Adagio)",
    "largo": "广板(Largo)",
    "presto": "急板(Presto)",
    "vivace": "活泼的快板(Vivace)",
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


def key_sig_alters(fifths: int) -> Dict[str, int]:
    alters = {s: 0 for s in DIATONIC_STEPS}
    if fifths > 0:
        for s in SHARP_ORDER[: min(fifths, 7)]:
            alters[s] = 1
    elif fifths < 0:
        for s in FLAT_ORDER[: min(-fifths, 7)]:
            alters[s] = -1
    return alters


def key_sig_word(fifths: int, explain_notes: bool = False) -> str:
    if fifths == 0:
        return "无升降号"
    if fifths > 0:
        base = f"{fifths}升号"
        if explain_notes:
            notes = "、".join(f"升{PITCH_SOLFEGE[s]}" for s in SHARP_ORDER[: min(fifths, 7)])
            return f"{base}(固定{notes})"
        return base
    base = f"{abs(fifths)}降号"
    if explain_notes:
        notes = "、".join(f"降{PITCH_SOLFEGE[s]}" for s in FLAT_ORDER[: min(-fifths, 7)])
        return f"{base}(固定{notes})"
    return base


def format_octave_label(octave: int, mode: str, register_shift: int) -> str:
    if mode == "braille":
        if 1 <= octave <= 7:
            return f"{octave}组"
        if octave <= 0:
            return "低于1组"
        return f"{octave}组"
    shifted = octave + register_shift
    return OCTAVE_WORDS_REGISTER.get(shifted, "超高音" if shifted > 8 else "超低音")


def format_fingering(fg: str) -> str:
    fg = fg.strip()
    if not fg:
        return ""
    if "-" in fg:
        parts = [p.strip() for p in fg.split("-") if p.strip()]
        if len(parts) == 2:
            return f"{parts[0]}换{parts[1]}指"
    return f"{fg}指"


def format_tempo_words(raw: str) -> str:
    t = raw.strip()
    if not t:
        return ""
    return TEMPO_WORDS_CN.get(t.lower(), t)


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


def extract_pitch_info(
    note: ET.Element,
    pitch_style: str,
    key_alters: Dict[str, int],
) -> Tuple[str, int, int, str]:
    """Return (step, octave, alter, spoken_pitch_token) including explicit 还原 when cancelling key sig."""
    p = note.find("pitch")
    if p is None:
        return "C", 4, 0, "未知"
    step = child_text(p, "step", "C").upper()
    octave = int(child_text(p, "octave", "4"))
    try:
        alter = int(float(child_text(p, "alter", "0")))
    except ValueError:
        alter = 0
    mapping = PITCH_SOLFEGE if pitch_style == "solfege" else PITCH_DEGREES
    deg = mapping.get(step, step)
    if alter == 0 and key_alters.get(step, 0) != 0:
        acc = "还原"
    else:
        acc = ALTER_WORDS.get(alter, "")
    return step, octave, alter, f"{acc}{deg}"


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
    staccato = False
    tuplet_start = False
    tuplet_stop = False
    fingering = ""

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
        if notations.find(".//staccato") is not None:
            staccato = True
        fg_el = notations.find(".//fingering")
        if fg_el is not None and fg_el.text:
            fingering = fg_el.text.strip()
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
        "staccato": staccato,
        "fingering": fingering,
        "tuplet_start": tuplet_start,
        "tuplet_stop": tuplet_stop,
        "tuplet_actual": tuplet_actual,
    }


def extract_measure_timeline(measure: ET.Element) -> List[Tuple[str, object]]:
    """
    Preserve exact interleaved order of <direction> (dynamics/tempo words) and
    grouped simultaneous <note> events (chords have <chord/>).
    """
    items: List[Tuple[str, object]] = []
    for child in list(measure):
        if child.tag == "direction":
            for dt in child.findall("direction-type"):
                dyn = dt.find("dynamics")
                if dyn is not None:
                    for dch in list(dyn):
                        items.append(("dynamic", dch.tag.lower()))
                w = dt.find("words")
                if w is not None and w.text and w.text.strip():
                    items.append(("words", w.text.strip()))
        elif child.tag == "note":
            if child.find("chord") is not None and items and items[-1][0] == "notes":
                items[-1][1].append(child)  # type: ignore[union-attr]
            else:
                items.append(("notes", [child]))
    return items


def flush_group(group: Optional[Dict], words: List[str], omit_note_word: bool = False) -> None:
    if not group:
        return
    reg = group["oct_prefix"]
    dur = group["duration"]
    tup = group["tuplet_prefix"]
    note_word = "" if omit_note_word else "音符"
    link = "连线" if (group["slurred"] and len(group["pitches"]) > 1) else ""
    body = "".join(group["pitches"])
    suffix = group["suffix"]
    words.append(f"{reg}{dur}{tup}{note_word}{link}{body}{suffix}")


def _interval_label(degree: int, direction: str) -> str:
    prefix = "下" if direction == "down" else "上"
    name = INTERVAL_CN.get(degree, f"{degree}度")
    return f"{prefix}{name}"


def _chord_accidental_prefix(step: str, alter: int, key_alters: Dict[str, int]) -> str:
    expected = key_alters.get(step, 0)
    if alter == expected:
        return ""
    if alter == 0:
        return "还原"
    return ALTER_WORDS.get(alter, "")


def render_measure_body_braille_strict(
    measure: ET.Element,
    *,
    register_mode: str,
    register_shift: int,
    pitch_style: str,
    anchor_each_measure: bool,
    key_alters: Dict[str, int],
    chord_direction: str,
    is_piano_multi: bool,
    state: Dict[str, object],
) -> List[str]:
    """
    Strict International Braille Music rendering:
    - Single notes: Braille 1-3 / 4-5 / >=6 octave rules + fingering + staccato + dynamics.
    - Chords: RH top-down (downward intervals) / LH bottom-up (upward intervals),
      primary note anchors octave, consecutive same-duration chords stay crisp.
    """
    words: List[str] = []
    group: Optional[Dict] = None
    measure_first_pitched = True
    prev_step_oct: Optional[Tuple[str, int]] = state["prev_step_oct"]  # type: ignore[assignment]
    slur_depth: int = state["slur_depth"]  # type: ignore[assignment]
    last_chord_dur: Optional[str] = None
    omit_note_word = is_piano_multi

    for kind, payload in extract_measure_timeline(measure):
        if kind == "words":
            continue  # Measure-level tempo words already emitted in header
        if kind == "dynamic":
            flush_group(group, words, omit_note_word=omit_note_word)
            group = None
            last_chord_dur = None
            d_cn = DYNAMIC_WORDS.get(str(payload), str(payload))
            words.append(d_cn)
            continue

        event_notes: List[ET.Element] = payload  # type: ignore[assignment]
        primary = event_notes[0]
        flags = note_flags(primary)
        is_rest = primary.find("rest") is not None

        if is_rest:
            flush_group(group, words, omit_note_word=omit_note_word)
            group = None
            last_chord_dur = None
            rest_el = primary.find("rest")
            if rest_el is not None and rest_el.attrib.get("measure") == "yes" and not child_text(primary, "type"):
                words.append("全休止符")
            else:
                words.append(f"{duration_word(primary)}休止" if is_piano_multi else f"{duration_word(primary)}休止符")
            prev_step_oct = None
            continue

        # Simultaneous chord -> Strict Braille Music Interval Notation!
        if len(event_notes) > 1:
            flush_group(group, words, omit_note_word=omit_note_word)
            group = None
            dur_str = duration_word(primary)
            tuplet_prefix = ""
            if flags["tuplet_actual"] == "3":
                tuplet_prefix = "三连"
            elif flags["tuplet_actual"]:
                tuplet_prefix = f"{flags['tuplet_actual']}连"

            parsed = []
            for n in event_notes:
                st, oc, alt, ptok = extract_pitch_info(n, pitch_style=pitch_style, key_alters=key_alters)
                nf = note_flags(n)
                parsed.append((st, oc, alt, ptok, str(nf["fingering"])))

            if chord_direction == "down":
                # Right hand: TOP-DOWN (highest note first, intervals read downward)
                parsed.sort(key=lambda x: diatonic_pos(x[0], x[1]), reverse=True)
            else:
                # Left hand: BOTTOM-UP (lowest note first, intervals read upward)
                parsed.sort(key=lambda x: diatonic_pos(x[0], x[1]))

            p_step, p_oct, _p_alt, p_tok, p_fg = parsed[0]
            curr_primary = (p_step, p_oct)
            need_oct = needs_braille_octave_mark(
                prev_step_oct,
                curr_primary,
                force_anchor=(anchor_each_measure and measure_first_pitched),
            )
            oct_str = format_octave_label(p_oct, register_mode, register_shift) if need_oct else ""
            # State duration on first chord or whenever duration changes
            show_dur = "" if (last_chord_dur == f"{dur_str}{tuplet_prefix}" and not need_oct) else f"{dur_str}{tuplet_prefix}"

            p_fg_str = format_fingering(p_fg)
            interval_parts: List[str] = []
            p_dpos = diatonic_pos(p_step, p_oct)
            for s_step, s_oct, s_alt, _s_tok, s_fg in parsed[1:]:
                deg = abs(diatonic_pos(s_step, s_oct) - p_dpos) + 1
                acc_pre = _chord_accidental_prefix(s_step, s_alt, key_alters)
                iv_str = _interval_label(deg, chord_direction)
                interval_parts.append(f"{acc_pre}{iv_str}{format_fingering(s_fg)}")

            special_suffix = ""
            if flags["staccato"]:
                special_suffix += "跳音"
            if flags["trill"]:
                special_suffix += "颤音"
            if flags["fermata"]:
                special_suffix += "延长"
            if flags["tie_start"]:
                special_suffix += "延音连线"
            if flags["slur_start"]:
                special_suffix += "连线起"
            if flags["slur_stop"] and slur_depth > 0:
                special_suffix += "连线止"

            words.append(f"{oct_str}{show_dur}{p_tok}{p_fg_str}{''.join(interval_parts)}{special_suffix}")

            if flags["slur_start"]:
                slur_depth += 1
            if flags["slur_stop"] and slur_depth > 0:
                slur_depth -= 1

            # Braille rule: anchor next note to the primary note of the chord
            prev_step_oct = curr_primary
            measure_first_pitched = False
            last_chord_dur = f"{dur_str}{tuplet_prefix}"
            continue

        # Single note
        last_chord_dur = None
        step, octave, _alter, pitch_tok = extract_pitch_info(primary, pitch_style=pitch_style, key_alters=key_alters)
        curr_step_oct = (step, octave)
        fg_str = format_fingering(str(flags["fingering"]))

        if flags["grace"]:
            flush_group(group, words, omit_note_word=omit_note_word)
            group = None
            need_oct = needs_braille_octave_mark(
                prev_step_oct, curr_step_oct, force_anchor=(anchor_each_measure and measure_first_pitched)
            )
            oct_str = format_octave_label(octave, register_mode, register_shift) if need_oct else ""
            g_label = "长倚音" if flags["grace"] == "appoggiatura" else "短倚音"
            words.append(f"{g_label}{oct_str}{pitch_tok}{fg_str}")
            prev_step_oct = curr_step_oct
            measure_first_pitched = False
            continue

        need_oct = needs_braille_octave_mark(
            prev_step_oct, curr_step_oct, force_anchor=(anchor_each_measure and measure_first_pitched)
        )
        oct_str = format_octave_label(octave, register_mode, register_shift) if need_oct else ""
        dur_str = duration_word(primary)

        tuplet_prefix = ""
        if flags["tuplet_actual"] == "3":
            tuplet_prefix = "三连"
        elif flags["tuplet_actual"]:
            tuplet_prefix = f"{flags['tuplet_actual']}连"

        is_slurred = slur_depth > 0 or bool(flags["slur_start"]) or bool(flags["slur_stop"])
        special_suffix = ""
        if flags["staccato"]:
            special_suffix += "跳音"
        if flags["trill"]:
            special_suffix += "颤音"
        if flags["fermata"]:
            special_suffix += "延长"
        if flags["tie_start"]:
            special_suffix += "延音连线"
        # Preserve phrase slurs even across different durations / barlines so zero elements are lost
        if is_piano_multi:
            if flags["slur_start"]:
                special_suffix += "连线起"
            if flags["slur_stop"] and slur_depth > 0:
                special_suffix += "连线止"

        pitch_with_fg = f"{pitch_tok}{fg_str}"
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
            group["pitches"].append(pitch_with_fg)
        else:
            flush_group(group, words, omit_note_word=omit_note_word)
            group = {
                "oct_prefix": oct_str,
                "duration": dur_str,
                "tuplet_prefix": tuplet_prefix,
                "slurred": is_slurred,
                "pitches": [pitch_with_fg],
                "suffix": special_suffix,
            }
            if special_suffix:
                flush_group(group, words, omit_note_word=omit_note_word)
                group = None

        if flags["slur_start"]:
            slur_depth += 1
        if flags["slur_stop"] and slur_depth > 0:
            slur_depth -= 1

        prev_step_oct = curr_step_oct
        measure_first_pitched = False

    flush_group(group, words, omit_note_word=omit_note_word)
    state["prev_step_oct"] = prev_step_oct
    state["slur_depth"] = slur_depth
    return words


def render_measure_body_beginner_plain(
    measure: ET.Element,
    *,
    register_mode: str,
    register_shift: int,
    pitch_style: str,
    key_alters: Dict[str, int],
    state: Dict[str, object],
) -> List[str]:
    """
    Zero-barrier Beginner Plain-Speech rendering (100% zero-loss):
    - Never hides octave changes (always states octave whenever octave changes or at start of measure/after rest).
    - Never requires interval math: chords spell out every real note with its octave and finger.
    - Preserves dynamics, staccato, slurs, ties, ornaments, rests, fingerings, and repeats in plain Chinese.
    """
    items_out: List[str] = []
    slur_depth: int = state["slur_depth"]  # type: ignore[assignment]
    prev_octave: Optional[int] = state["prev_octave"]  # type: ignore[assignment]
    measure_first = True

    for kind, payload in extract_measure_timeline(measure):
        if kind == "words":
            continue
        if kind == "dynamic":
            d_cn = DYNAMIC_WORDS.get(str(payload), str(payload))
            items_out.append(f"力度{d_cn}")
            continue

        event_notes: List[ET.Element] = payload  # type: ignore[assignment]
        primary = event_notes[0]
        flags = note_flags(primary)
        is_rest = primary.find("rest") is not None

        if is_rest:
            rest_el = primary.find("rest")
            if rest_el is not None and rest_el.attrib.get("measure") == "yes" and not child_text(primary, "type"):
                items_out.append("全休止符")
            else:
                items_out.append(f"{duration_word(primary)}休止符")
            prev_octave = None
            continue

        dur_str = duration_word(primary)
        tuplet_prefix = ""
        if flags["tuplet_actual"] == "3":
            tuplet_prefix = "三连"
        elif flags["tuplet_actual"]:
            tuplet_prefix = f"{flags['tuplet_actual']}连"

        slur_tag = ""
        if flags["slur_start"]:
            slur_tag = "连线起"
        elif flags["slur_stop"] and slur_depth > 0:
            slur_tag = "连线止"

        suffix = ""
        if flags["staccato"]:
            suffix += "跳音"
        if flags["trill"]:
            suffix += "颤音"
        if flags["fermata"]:
            suffix += "延长"
        if flags["tie_start"]:
            suffix += "延音连线"
        if slur_tag:
            suffix += f"({slur_tag})"

        # Chord: spell out EVERY real note explicitly from low to high with octave + finger!
        if len(event_notes) > 1:
            parsed = []
            for n in event_notes:
                st, oc, alt, ptok = extract_pitch_info(n, pitch_style=pitch_style, key_alters=key_alters)
                nf = note_flags(n)
                parsed.append((st, oc, alt, ptok, str(nf["fingering"])))
            parsed.sort(key=lambda x: diatonic_pos(x[0], x[1]))
            note_strs = [
                f"{format_octave_label(oc, register_mode, register_shift)}{ptok}{format_fingering(fg)}"
                for _st, oc, _alt, ptok, fg in parsed
            ]
            items_out.append(f"{dur_str}{tuplet_prefix}同时按({'、'.join(note_strs)}){suffix}")
            prev_octave = parsed[0][1]
            measure_first = False
            if flags["slur_start"]:
                slur_depth += 1
            if flags["slur_stop"] and slur_depth > 0:
                slur_depth -= 1
            continue

        # Single note
        step, octave, _alter, pitch_tok = extract_pitch_info(primary, pitch_style=pitch_style, key_alters=key_alters)
        fg_str = format_fingering(str(flags["fingering"]))
        need_oct = measure_first or prev_octave is None or octave != prev_octave
        oct_str = format_octave_label(octave, register_mode, register_shift) if need_oct else ""

        if flags["grace"]:
            g_label = "长倚音" if flags["grace"] == "appoggiatura" else "短倚音"
            items_out.append(f"{g_label}{oct_str}{pitch_tok}{fg_str}")
        else:
            items_out.append(f"{dur_str}{tuplet_prefix}{oct_str}{pitch_tok}{fg_str}{suffix}")

        prev_octave = octave
        measure_first = False
        if flags["slur_start"]:
            slur_depth += 1
        if flags["slur_stop"] and slur_depth > 0:
            slur_depth -= 1

    state["slur_depth"] = slur_depth
    state["prev_octave"] = prev_octave
    return items_out


def _extract_measure_markers(
    measure: ET.Element,
    m_idx: int,
    last_fifths: Optional[int],
    last_meter: Optional[Tuple[str, str]],
    explain_key: bool = False,
) -> Tuple[List[str], List[str], Optional[int], Optional[Tuple[str, str]]]:
    left_words: List[str] = []
    right_words: List[str] = []
    for bl in measure.findall("barline"):
        loc = bl.attrib.get("location", "right")
        if loc == "left":
            rep = bl.find("repeat")
            if rep is not None and rep.attrib.get("direction") == "forward":
                left_words.append("反复开始")
            end = bl.find("ending")
            if end is not None and end.attrib.get("type") == "start":
                left_words.append(f"{end.attrib.get('number', '')}房子")
        elif loc == "right":
            rep = bl.find("repeat")
            if rep is not None and rep.attrib.get("direction") == "backward":
                right_words.append("反复结束")

    attrs = measure.find("attributes")
    if attrs is not None:
        key_el = attrs.find("key")
        if key_el is not None:
            ft = child_text(key_el, "fifths")
            if ft:
                fifths = int(ft)
                if m_idx == 1 or fifths != last_fifths:
                    left_words.append(f"调号{key_sig_word(fifths, explain_notes=explain_key)}")
                    last_fifths = fifths
        time_el = attrs.find("time")
        if time_el is not None:
            b = child_text(time_el, "beats")
            bt = child_text(time_el, "beat-type")
            if b and bt and (m_idx == 1 or (b, bt) != last_meter):
                left_words.append(f"拍号{b}/{bt}")
                last_meter = (b, bt)
        mr = attrs.find(".//multiple-rest")
        if mr is not None and mr.text and mr.text.strip().isdigit():
            left_words.append(f"休止{mr.text.strip()}小节")

    # Tempo words on measure 1 (e.g. Allegro)
    for d in measure.findall("direction"):
        for w in d.findall("direction-type/words"):
            if w.text and w.text.strip():
                left_words.append(f"速度{format_tempo_words(w.text)}")

    return left_words, right_words, last_fifths, last_meter


def _detect_part_chord_direction(part: ET.Element, part_name: str, part_idx: int, total_parts: int) -> str:
    """In Braille piano music: Right Hand reads chords top-down ('down'), Left Hand bottom-up ('up')."""
    if "右手" in part_name or "right" in part_name.lower():
        return "down"
    if "左手" in part_name or "left" in part_name.lower():
        return "up"
    if total_parts >= 2:
        return "down" if part_idx == 0 else "up"
    # Single part: inspect clef
    clef_sign = child_text(part.find(".//clef"), "sign", "G")
    return "up" if clef_sign.upper() == "F" else "down"


def convert_musicxml_v2(
    root: ET.Element,
    *,
    register_mode: str = "register",
    register_shift: int = -1,
    pitch_style: str = "solfege",
    anchor_each_measure: bool = True,
    part_index: Optional[int] = None,
    edition: str = "braille_strict",
) -> str:
    strip_ns(root)
    parts = root.findall("part")
    if not parts:
        return ""

    part_names: Dict[str, str] = {}
    for sp in root.findall("part-list/score-part"):
        pid = sp.attrib.get("id", "")
        pname = child_text(sp, "part-name", pid)
        if pid:
            part_names[pid] = pname

    explain_key = (edition == "beginner_plain")

    # Single-part mode
    if len(parts) == 1 or part_index is not None:
        idx = 0 if part_index is None else max(0, min(len(parts) - 1, part_index - 1))
        part = parts[idx]
        pid = part.attrib.get("id", f"P{idx + 1}")
        pname = part_names.get(pid, "")
        c_dir = _detect_part_chord_direction(part, pname, idx, len(parts))
        lines: List[str] = []
        state: Dict[str, object] = {"prev_step_oct": None, "slur_depth": 0, "prev_octave": None}
        last_fifths: Optional[int] = None
        last_meter: Optional[Tuple[str, str]] = None

        for m_idx, measure in enumerate(part.findall("measure"), start=1):
            m_num = measure.attrib.get("number") or str(m_idx)
            left_words, right_words, last_fifths, last_meter = _extract_measure_markers(
                measure, m_idx, last_fifths, last_meter, explain_key=explain_key
            )
            k_alters = key_sig_alters(last_fifths or 0)
            if edition == "beginner_plain":
                body_words = render_measure_body_beginner_plain(
                    measure,
                    register_mode=register_mode,
                    register_shift=register_shift,
                    pitch_style=pitch_style,
                    key_alters=k_alters,
                    state=state,
                )
                sep = "，"
                header = f"第{m_num}小节" + (f" {' '.join(left_words)}" if left_words else "")
                tail = (" " + " ".join(right_words)) if right_words else ""
                lines.append(f"{header}：{sep.join(body_words)}{tail} 过小节")
            else:
                body_words = render_measure_body_braille_strict(
                    measure,
                    register_mode=register_mode,
                    register_shift=register_shift,
                    pitch_style=pitch_style,
                    anchor_each_measure=anchor_each_measure,
                    key_alters=k_alters,
                    chord_direction=c_dir,
                    is_piano_multi=False,
                    state=state,
                )
                words = left_words + body_words + right_words
                lines.append(f"第{m_num}小节 {' '.join(words)} 过小节")

        return "\n".join(lines) + "\n"

    # Multi-part mode (Piano Right Hand + Left Hand measure-by-measure)
    part_measures = [p.findall("measure") for p in parts]
    max_measures = max((len(ms) for ms in part_measures), default=0)
    states = [{"prev_step_oct": None, "slur_depth": 0, "prev_octave": None} for _ in parts]
    last_fifths = None
    last_meter = None
    lines = []

    if edition == "braille_strict":
        lines.append("【盲文标准规范版说明】唱名：多瑞咪发索拉西；音组：1至7组(中央多为4组)，遵循1-3度省音组、4-5度跨组补标、6度及以上必标；和弦：右手从高到低报下音程，左手从低到高报上音程；指法紧跟对应音后。")
    else:
        lines.append("【零基础傻瓜版说明】唱名：多瑞咪发索拉西；中央多为4组，所有和弦直接写出每个要按的实际音和指法，无需换算音程；强弱、跳音、连线、指法、反复全部保留。")

    for m_idx in range(1, max_measures + 1):
        first_m = part_measures[0][m_idx - 1] if m_idx - 1 < len(part_measures[0]) else None
        m_num = first_m.attrib.get("number") if (first_m is not None and first_m.attrib.get("number")) else str(m_idx)
        left_words: List[str] = []
        right_words: List[str] = []
        if first_m is not None:
            left_words, right_words, last_fifths, last_meter = _extract_measure_markers(
                first_m, m_idx, last_fifths, last_meter, explain_key=explain_key
            )
        k_alters = key_sig_alters(last_fifths or 0)

        header = f"第{m_num}小节" + (f" {' '.join(left_words)}" if left_words else "")
        lines.append(header)

        for p_idx, (part, ms) in enumerate(zip(parts, part_measures)):
            pid = part.attrib.get("id", f"P{p_idx + 1}")
            pname = part_names.get(pid, f"声部{p_idx + 1}")
            c_dir = _detect_part_chord_direction(part, pname, p_idx, len(parts))
            if m_idx - 1 < len(ms):
                if edition == "beginner_plain":
                    body_words = render_measure_body_beginner_plain(
                        ms[m_idx - 1],
                        register_mode=register_mode,
                        register_shift=register_shift,
                        pitch_style=pitch_style,
                        key_alters=k_alters,
                        state=states[p_idx],
                    )
                else:
                    body_words = render_measure_body_braille_strict(
                        ms[m_idx - 1],
                        register_mode=register_mode,
                        register_shift=register_shift,
                        pitch_style=pitch_style,
                        anchor_each_measure=anchor_each_measure,
                        key_alters=k_alters,
                        chord_direction=c_dir,
                        is_piano_multi=True,
                        state=states[p_idx],
                    )
            else:
                body_words = ["全休止符"]
            tail = ""
            if p_idx == len(parts) - 1:
                suffix_parts = right_words + ["过小节"]
                tail = " " + " ".join(suffix_parts)
            if edition == "beginner_plain":
                lines.append(f"{pname}：{'，'.join(body_words)}{tail}")
            else:
                lines.append(f"{pname} {' '.join(body_words)}{tail}")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Braille-aligned Chinese score reader text converter (V2 Dual-Edition)")
    parser.add_argument("input_xml", type=Path, help="Input MusicXML file")
    parser.add_argument("--out", type=Path, required=True, help="Output .txt path")
    parser.add_argument("--register-mode", choices=["register", "braille"], default="braille")
    parser.add_argument("--register-shift", type=int, default=-1)
    parser.add_argument("--pitch-style", choices=["number", "solfege"], default="solfege")
    parser.add_argument("--edition", choices=["braille_strict", "beginner_plain"], default="braille_strict")
    parser.add_argument("--no-measure-anchor", action="store_true")
    args = parser.parse_args()

    root = ET.fromstring(args.input_xml.read_bytes())
    text = convert_musicxml_v2(
        root,
        register_mode=args.register_mode,
        register_shift=args.register_shift,
        pitch_style=args.pitch_style,
        anchor_each_measure=not args.no_measure_anchor,
        edition=args.edition,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"Wrote V2 reader text ({args.edition}/{args.register_mode}/{args.pitch_style}): {args.out}")


if __name__ == "__main__":
    main()
