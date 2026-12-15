#!/usr/bin/env python3
"""
Deterministic Score Verifier, MusicXML Exporter, and Expressive Listening MIDI Renderer (V2).

Features:
1. Validates exact beat counts per measure against time signature.
2. Applies key-signature defaults and within-measure accidental carry-over automatically.
3. Distinguishes unslashed appoggiaturas ("grace": "appoggiatura") vs slashed acciaccaturas
   ("grace": "acciaccatura" or true), and trills ("trill": true, "trill_turn": true/false).
4. Exports faithful MusicXML (with <grace> and <trill-mark>) + accessible Chinese reader texts.
5. Renders a musically faithful listening MIDI via music21 that REALIZES appoggiaturas
   (stealing authentic classical duration from the principal note) and trills (with optional
   classical 2-note Nachschlag closing turn) so blind musicians hear the true musical phrasing.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import music21 as m21


DIVISIONS = 480

TYPE_TO_QUARTERS: Dict[str, Fraction] = {
    "whole": Fraction(4, 1),
    "half": Fraction(2, 1),
    "quarter": Fraction(1, 1),
    "eighth": Fraction(1, 2),
    "16th": Fraction(1, 4),
    "32nd": Fraction(1, 8),
}

SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"]
FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"]
DIATONIC_STEPS = ["C", "D", "E", "F", "G", "A", "B"]

TONIC_TO_FIFTHS: Dict[str, int] = {
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
    "F": -1, "BB": -2, "EB": -3, "AB": -4, "DB": -5, "GB": -6, "CB": -7,
}


def tonic_to_fifths(tonic: str) -> int:
    t = tonic.strip().upper().replace("♯", "#").replace("♭", "B")
    if t not in TONIC_TO_FIFTHS:
        raise ValueError(f"Unsupported Jianpu key_tonic: {tonic!r}")
    return TONIC_TO_FIFTHS[t]


def parse_jianpu_token(token: str, key_tonic: str, base_octave: int = 4) -> Tuple[str, int, int]:
    """
    Convert movable-do Jianpu token (e.g. '1', '3', '#4', 'b7', "1'", '6,') in key_tonic (e.g. 'D')
    into exact concert (step, alter, octave).
    """
    tok = token.strip().replace("♯", "#").replace("♭", "b").replace("♮", "n")
    rel_acc = 0
    force_natural = False
    if tok.startswith("##"):
        rel_acc = 2
        tok = tok[2:]
    elif tok.startswith("bb"):
        rel_acc = -2
        tok = tok[2:]
    elif tok.startswith("#"):
        rel_acc = 1
        tok = tok[1:]
    elif tok.startswith("b"):
        rel_acc = -1
        tok = tok[1:]
    elif tok.startswith("n"):
        force_natural = True
        tok = tok[1:]

    if not tok or tok[0] not in "1234567":
        raise ValueError(f"Invalid Jianpu token: {token!r}")
    deg = int(tok[0]) - 1
    suffix = tok[1:]
    oct_shift = suffix.count("'") + suffix.count("^") - suffix.count(",") - suffix.count("_")

    fifths = tonic_to_fifths(key_tonic)
    base_key = key_signature_alters(fifths)
    tonic_step = key_tonic.strip()[0].upper()
    idx = DIATONIC_STEPS.index(tonic_step) + deg
    step = DIATONIC_STEPS[idx % 7]
    oct_carry = idx // 7
    octave = base_octave + oct_carry + oct_shift
    alter = 0 if force_natural else (base_key[step] + rel_acc)
    return step, alter, octave


def key_signature_alters(fifths: int) -> Dict[str, int]:
    alters = {k: 0 for k in DIATONIC_STEPS}
    if fifths > 0:
        for step in SHARP_ORDER[:fifths]:
            alters[step] = 1
    elif fifths < 0:
        for step in FLAT_ORDER[:-fifths]:
            alters[step] = -1
    return alters


def parse_pitch_token(token: str) -> Tuple[str, Optional[int], int]:
    tok = token.strip()
    if len(tok) < 2:
        raise ValueError(f"Invalid pitch token: {token!r}")
    step = tok[0].upper()
    if step not in DIATONIC_STEPS:
        raise ValueError(f"Invalid pitch letter in {token!r}")
    rest = tok[1:]
    explicit: Optional[int] = None
    if rest.startswith("##"):
        explicit = 2
        rest = rest[2:]
    elif rest.startswith("bb"):
        explicit = -2
        rest = rest[2:]
    elif rest.startswith("#"):
        explicit = 1
        rest = rest[1:]
    elif rest.startswith("b"):
        explicit = -1
        rest = rest[1:]
    elif rest.startswith("n") or rest.startswith("♮"):
        explicit = 0
        rest = rest[1:]
    octave = int(rest)
    return step, explicit, octave


def diatonic_neighbor(step: str, octave: int, delta: int, base_key: Dict[str, int]) -> Tuple[str, int, int]:
    idx = DIATONIC_STEPS.index(step) + delta
    new_oct = octave
    while idx >= 7:
        idx -= 7
        new_oct += 1
    while idx < 0:
        idx += 7
        new_oct -= 1
    new_step = DIATONIC_STEPS[idx]
    return new_step, base_key[new_step], new_oct


TYPE_ALIASES: Dict[str, str] = {
    "sixteenth": "16th",
    "thirty-second": "32nd",
    "thirtysecond": "32nd",
    "sixty-fourth": "64th",
}


def normalize_type_name(t: str) -> str:
    tl = str(t).strip().lower()
    return TYPE_ALIASES.get(tl, tl)


def event_duration_quarters(ev: Dict) -> Fraction:
    if ev.get("grace"):
        return Fraction(0, 1)
    ev["type"] = normalize_type_name(ev["type"])
    base = TYPE_TO_QUARTERS[ev["type"]]
    dots = int(ev.get("dots", 0))
    if dots == 1:
        base = base * Fraction(3, 2)
    elif dots == 2:
        base = base * Fraction(7, 4)
    tup = ev.get("tuplet")
    if tup and len(tup) == 2:
        actual, normal = int(tup[0]), int(tup[1])
        base = base * Fraction(normal, actual)
    return base


def _resolve_measures_list(
    measures: List[Dict],
    fifths: int,
    expected_quarters: Fraction,
    part_label: str = "",
    key_tonic: Optional[str] = None,
    jianpu_base_octave: int = 4,
) -> Tuple[List[Dict], List[str]]:
    curr_tonic = key_tonic
    curr_fifths = tonic_to_fifths(curr_tonic) if (curr_tonic and fifths is None) else int(fifths or 0)
    base_key = key_signature_alters(curr_fifths)
    warnings: List[str] = []
    resolved_measures: List[Dict] = []
    prefix = f"[{part_label}] " if part_label else ""

    for m in measures:
        m_num = m["number"]
        key_change_fifths: Optional[int] = None
        if "key_tonic" in m and m["key_tonic"]:
            curr_tonic = str(m["key_tonic"]).strip()
            new_f = tonic_to_fifths(curr_tonic)
            if new_f != curr_fifths:
                curr_fifths = new_f
                base_key = key_signature_alters(curr_fifths)
                key_change_fifths = curr_fifths
        elif "fifths" in m and m["fifths"] is not None:
            new_f = int(m["fifths"])
            if new_f != curr_fifths:
                curr_fifths = new_f
                base_key = key_signature_alters(curr_fifths)
                key_change_fifths = curr_fifths
        allow_incomplete = bool(m.get("pickup") or m.get("incomplete") or m.get("free_rhythm"))
        measure_alters: Dict[Tuple[str, int], int] = {}
        total_q = Fraction(0, 1)
        resolved_events: List[Dict] = []

        for ev in m["events"]:
            if str(ev.get("jianpu", "")).strip() == "0":
                ev["rest"] = True
            q = event_duration_quarters(ev)
            total_q += q
            rec = dict(ev)
            rec["quarters"] = q
            rec["duration_ticks"] = int(round(q * DIVISIONS))

            if not ev.get("rest"):
                if "jianpu" in ev and ev["jianpu"] is not None:
                    tonic_use = curr_tonic or "C"
                    step, alter, octave = parse_jianpu_token(str(ev["jianpu"]), tonic_use, jianpu_base_octave)
                    rec["step"] = step
                    rec["alter"] = alter
                    rec["octave"] = octave
                elif "pitches" in ev and ev["pitches"]:
                    resolved_chord = []
                    fingers_list = ev.get("fingers") or []
                    for p_i, pt in enumerate(ev["pitches"]):
                        step, explicit, octave = parse_pitch_token(pt)
                        if explicit is not None:
                            alter = explicit
                            measure_alters[(step, octave)] = alter
                        elif (step, octave) in measure_alters:
                            alter = measure_alters[(step, octave)]
                        else:
                            alter = base_key[step]
                        fg = str(fingers_list[p_i]).strip() if (p_i < len(fingers_list) and fingers_list[p_i] is not None) else ""
                        resolved_chord.append({"step": step, "alter": alter, "octave": octave, "finger": fg})
                    rec["chord_notes"] = resolved_chord
                    # Keep bottom note on top-level fields for compatibility
                    rec["step"] = resolved_chord[0]["step"]
                    rec["alter"] = resolved_chord[0]["alter"]
                    rec["octave"] = resolved_chord[0]["octave"]
                else:
                    step, explicit, octave = parse_pitch_token(ev["pitch"])
                    if explicit is not None:
                        alter = explicit
                        # Standard notation: explicit accidental applies to same step+octave for rest of measure
                        # (including when first introduced on a grace note / appoggiatura!)
                        measure_alters[(step, octave)] = alter
                    elif (step, octave) in measure_alters:
                        alter = measure_alters[(step, octave)]
                    else:
                        alter = base_key[step]
                    rec["step"] = step
                    rec["alter"] = alter
                    rec["octave"] = octave
            resolved_events.append(rec)

        if not allow_incomplete and total_q != expected_quarters:
            warnings.append(
                f"{prefix}Measure {m_num}: total duration {float(total_q)} quarters != expected {float(expected_quarters)}"
            )

        resolved_measures.append(
            {
                "number": m_num,
                "total_quarters": float(total_q),
                "events": resolved_events,
                "repeat_start": bool(m.get("repeat_start")),
                "repeat_end": bool(m.get("repeat_end")),
                "key_change_fifths": key_change_fifths,
                "fifths": curr_fifths,
            }
        )

    return resolved_measures, warnings


def validate_and_resolve(score_data: Dict) -> Tuple[List[Dict], List[str]]:
    key_tonic = str(score_data.get("key_tonic") or "").strip() or None
    if "fifths" in score_data and score_data["fifths"] is not None:
        fifths = int(score_data["fifths"])
    elif key_tonic:
        fifths = tonic_to_fifths(key_tonic)
        score_data["fifths"] = fifths
    else:
        fifths = 0
    jianpu_base_oct = int(score_data.get("jianpu_base_octave", 4))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))
    expected_quarters = Fraction(beats * 4, beat_type)

    if "parts" in score_data and score_data["parts"]:
        all_parts: List[Dict] = []
        all_warnings: List[str] = []
        for idx, pt in enumerate(score_data["parts"], start=1):
            pname = pt.get("name", f"Part{idx}")
            rm, ws = _resolve_measures_list(
                pt["measures"],
                fifths,
                expected_quarters,
                part_label=pname,
                key_tonic=key_tonic,
                jianpu_base_octave=jianpu_base_oct,
            )
            all_parts.append(
                {
                    "id": pt.get("id", f"P{idx}"),
                    "name": pname,
                    "clef": pt.get("clef", score_data.get("clef", "treble")),
                    "measures": rm,
                }
            )
            all_warnings.extend(ws)
        return all_parts, all_warnings

    return _resolve_measures_list(
        score_data["measures"],
        fifths,
        expected_quarters,
        key_tonic=key_tonic,
        jianpu_base_octave=jianpu_base_oct,
    )


def _write_part_measures_xml(
    part_el: ET.Element,
    resolved_measures: List[Dict],
    fifths: int,
    beats: int,
    beat_type: int,
    tempo: int,
    clef: str,
    include_tempo: bool = True,
    tempo_text: str = "",
) -> None:
    for idx, m in enumerate(resolved_measures):
        m_el = ET.SubElement(part_el, "measure", number=str(m["number"]))
        if m.get("repeat_start"):
            bl = ET.SubElement(m_el, "barline", location="left")
            ET.SubElement(bl, "bar-style").text = "heavy-light"
            ET.SubElement(bl, "repeat", direction="forward")
        if idx == 0:
            attr = ET.SubElement(m_el, "attributes")
            ET.SubElement(attr, "divisions").text = str(DIVISIONS)
            key = ET.SubElement(attr, "key")
            ET.SubElement(key, "fifths").text = str(fifths)
            time = ET.SubElement(attr, "time")
            ET.SubElement(time, "beats").text = str(beats)
            ET.SubElement(time, "beat-type").text = str(beat_type)
            cl = ET.SubElement(attr, "clef")
            if clef == "bass":
                ET.SubElement(cl, "sign").text = "F"
                ET.SubElement(cl, "line").text = "4"
            else:
                ET.SubElement(cl, "sign").text = "G"
                ET.SubElement(cl, "line").text = "2"

            if include_tempo:
                direction = ET.SubElement(m_el, "direction", placement="above")
                dt = ET.SubElement(direction, "direction-type")
                if tempo_text:
                    ET.SubElement(dt, "words").text = str(tempo_text)
                    dt2 = ET.SubElement(direction, "direction-type")
                else:
                    dt2 = dt
                metro = ET.SubElement(dt2, "metronome")
                ET.SubElement(metro, "beat-unit").text = "quarter"
                ET.SubElement(metro, "per-minute").text = str(tempo)
                ET.SubElement(direction, "sound", tempo=str(tempo))

        if idx > 0 and m.get("key_change_fifths") is not None:
            attr_kc = ET.SubElement(m_el, "attributes")
            key_kc = ET.SubElement(attr_kc, "key")
            ET.SubElement(key_kc, "fifths").text = str(m["key_change_fifths"])

        for ev in m["events"]:
            dyn_val = str(ev.get("dynamic") or "").strip().lower()
            if dyn_val:
                d_el = ET.SubElement(m_el, "direction", placement="below")
                dt_el = ET.SubElement(d_el, "direction-type")
                dyns_el = ET.SubElement(dt_el, "dynamics")
                ET.SubElement(dyns_el, dyn_val)

            grace_val = ev.get("grace")
            if ev.get("rest"):
                n_el = ET.SubElement(m_el, "note")
                ET.SubElement(n_el, "rest")
                ET.SubElement(n_el, "duration").text = str(ev["duration_ticks"])
                ET.SubElement(n_el, "type").text = ev["type"]
                for _ in range(int(ev.get("dots", 0))):
                    ET.SubElement(n_el, "dot")
                continue

            single_fg = str(ev.get("finger") or "").strip()
            chord_list = ev.get("chord_notes") or [{"step": ev["step"], "alter": ev["alter"], "octave": ev["octave"], "finger": single_fg}]
            for c_idx, cn in enumerate(chord_list):
                n_el = ET.SubElement(m_el, "note")
                if grace_val:
                    ET.SubElement(n_el, "grace", slash="no" if grace_val == "appoggiatura" else "yes")
                if c_idx > 0:
                    ET.SubElement(n_el, "chord")
                p_el = ET.SubElement(n_el, "pitch")
                ET.SubElement(p_el, "step").text = cn["step"]
                if cn["alter"] != 0:
                    ET.SubElement(p_el, "alter").text = str(cn["alter"])
                ET.SubElement(p_el, "octave").text = str(cn["octave"])

                if not grace_val:
                    ET.SubElement(n_el, "duration").text = str(ev["duration_ticks"])
                ET.SubElement(n_el, "type").text = ev["type"]
                for _ in range(int(ev.get("dots", 0))):
                    ET.SubElement(n_el, "dot")
                tup = ev.get("tuplet")
                if tup and len(tup) == 2 and not grace_val:
                    tm_el = ET.SubElement(n_el, "time-modification")
                    ET.SubElement(tm_el, "actual-notes").text = str(int(tup[0]))
                    ET.SubElement(tm_el, "normal-notes").text = str(int(tup[1]))

                note_fg = str(cn.get("finger") or "").strip()
                has_primary_notations = (c_idx == 0) and (
                    ev.get("slur_start")
                    or ev.get("slur_stop")
                    or ev.get("trill")
                    or ev.get("staccato")
                    or ev.get("fermata")
                    or ev.get("tuplet_start")
                    or ev.get("tuplet_stop")
                )
                if c_idx == 0:
                    if ev.get("tie_start"):
                        ET.SubElement(n_el, "tie", type="start")
                    if ev.get("tie_stop"):
                        ET.SubElement(n_el, "tie", type="stop")
                if has_primary_notations or note_fg:
                    notations = ET.SubElement(n_el, "notations")
                    if c_idx == 0:
                        if ev.get("slur_start"):
                            ET.SubElement(notations, "slur", type="start", number="1")
                        if ev.get("slur_stop"):
                            ET.SubElement(notations, "slur", type="stop", number="1")
                        if ev.get("tuplet_start"):
                            ET.SubElement(notations, "tuplet", type="start")
                        if ev.get("tuplet_stop"):
                            ET.SubElement(notations, "tuplet", type="stop")
                        if ev.get("trill"):
                            orn = ET.SubElement(notations, "ornaments")
                            ET.SubElement(orn, "trill-mark")
                        if ev.get("fermata"):
                            ET.SubElement(notations, "fermata")
                        if ev.get("staccato"):
                            arts = ET.SubElement(notations, "articulations")
                            ET.SubElement(arts, "staccato")
                    if note_fg:
                        tech = ET.SubElement(notations, "technical")
                        ET.SubElement(tech, "fingering").text = note_fg

        if m.get("repeat_end"):
            bl = ET.SubElement(m_el, "barline", location="right")
            ET.SubElement(bl, "bar-style").text = "light-heavy"
            ET.SubElement(bl, "repeat", direction="backward")


def build_musicxml(score_data: Dict, resolved: List[Dict]) -> ET.ElementTree:
    root = ET.Element("score-partwise", version="3.1")
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = score_data.get("title", "Score")

    fifths = int(score_data.get("fifths", 0))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))
    tempo = int(score_data.get("tempo", 92))
    tempo_text = str(score_data.get("tempo_text") or "").strip()
    part_list = ET.SubElement(root, "part-list")

    if "parts" in score_data and score_data["parts"]:
        for idx, pt in enumerate(resolved):
            sp = ET.SubElement(part_list, "score-part", id=pt["id"])
            ET.SubElement(sp, "part-name").text = pt["name"]
        for idx, pt in enumerate(resolved):
            part_el = ET.SubElement(root, "part", id=pt["id"])
            _write_part_measures_xml(
                part_el,
                pt["measures"],
                fifths,
                beats,
                beat_type,
                tempo,
                pt["clef"],
                include_tempo=(idx == 0),
                tempo_text=tempo_text,
            )
    else:
        sp = ET.SubElement(part_list, "score-part", id="P1")
        ET.SubElement(sp, "part-name").text = score_data.get("part_name", "Flute")
        part_el = ET.SubElement(root, "part", id="P1")
        _write_part_measures_xml(
            part_el,
            resolved,
            fifths,
            beats,
            beat_type,
            tempo,
            score_data.get("clef", "treble"),
            include_tempo=True,
            tempo_text=tempo_text,
        )

    ET.indent(root, space="  ")
    return ET.ElementTree(root)


def make_m21_note(step: str, alter: int, octave: int, q_len: Fraction) -> m21.note.Note:
    p = m21.pitch.Pitch(step)
    p.octave = octave
    if alter != 0:
        p.accidental = m21.pitch.Accidental(alter)
    n = m21.note.Note(p)
    n.quarterLength = float(q_len)
    return n


def _expand_simple_repeats(measures: List[Dict]) -> List[Dict]:
    """Expand standard A :||: B :| repeat sections cleanly for realistic listening MIDI."""
    out: List[Dict] = []
    sec_start = 0
    for idx, m in enumerate(measures):
        if m.get("repeat_start"):
            sec_start = idx
        out.append(m)
        if m.get("repeat_end"):
            out.extend(measures[sec_start : idx + 1])
            sec_start = idx + 1
    return out


def _render_part_to_m21(
    measures: List[Dict],
    fifths: int,
    beats: int,
    beat_type: int,
    tempo: int,
    instrument_name: str,
    expand_repeats: bool = False,
) -> m21.stream.Part:
    base_key = key_signature_alters(fifths)
    p = m21.stream.Part()
    if instrument_name.lower() == "piano":
        p.insert(0, m21.instrument.Piano())
    else:
        p.insert(0, m21.instrument.Flute())

    p.insert(0, m21.tempo.MetronomeMark(number=tempo))
    p.insert(0, m21.meter.TimeSignature(f"{beats}/{beat_type}"))
    p.insert(0, m21.key.KeySignature(fifths))

    seq = _expand_simple_repeats(measures) if expand_repeats else measures
    for m in seq:
        if m.get("key_change_fifths") is not None:
            base_key = key_signature_alters(int(m["key_change_fifths"]))
        events = m["events"]
        pending_graces: List[Dict] = []

        for ev in events:
            if ev.get("grace"):
                pending_graces.append(ev)
                continue

            q = ev["quarters"]
            if ev.get("rest"):
                pending_graces.clear()
                r = m21.note.Rest()
                r.quarterLength = float(q)
                p.append(r)
                continue

            rem_q = q
            if pending_graces:
                if len(pending_graces) == 1:
                    g = pending_graces[0]
                    pending_graces.clear()
                    if g.get("grace") == "appoggiatura":
                        if "steal_quarters" in g:
                            steal = Fraction(str(g["steal_quarters"]))
                        elif int(ev.get("dots", 0)) == 1:
                            steal = q * Fraction(1, 3)
                        else:
                            steal = q * Fraction(1, 2)
                        if steal >= rem_q:
                            steal = rem_q * Fraction(1, 2)
                        p.append(make_m21_note(g["step"], g["alter"], g["octave"], steal))
                        rem_q -= steal
                    else:
                        steal = min(Fraction(1, 8), rem_q * Fraction(1, 4))
                        p.append(make_m21_note(g["step"], g["alter"], g["octave"], steal))
                        rem_q -= steal
                else:
                    # Multi-note grace group (e.g. 2-note 32nd-note turn before principal note)
                    n_g = len(pending_graces)
                    per_g = min(Fraction(1, 10), rem_q * Fraction(1, 2 * n_g))
                    for g in pending_graces:
                        p.append(make_m21_note(g["step"], g["alter"], g["octave"], per_g))
                        rem_q -= per_g
                    pending_graces.clear()

            if ev.get("chord_notes") and len(ev["chord_notes"]) > 1:
                notes_obj = [make_m21_note(cn["step"], cn["alter"], cn["octave"], rem_q) for cn in ev["chord_notes"]]
                ch = m21.chord.Chord(notes_obj)
                ch.quarterLength = float(rem_q)
                p.append(ch)
            elif ev.get("trill"):
                upper_step, upper_alt, upper_oct = diatonic_neighbor(ev["step"], ev["octave"], +1, base_key)
                lower_step, lower_alt, lower_oct = diatonic_neighbor(ev["step"], ev["octave"], -1, base_key)
                unit = Fraction(1, 8)
                n_steps = int(rem_q / unit)
                if n_steps < 4:
                    p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q))
                else:
                    has_turn = bool(ev.get("trill_turn", True))
                    main_steps = n_steps - 2 if (has_turn and n_steps >= 6) else n_steps
                    for k in range(main_steps):
                        if k % 2 == 0:
                            p.append(make_m21_note(upper_step, upper_alt, upper_oct, unit))
                        else:
                            p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], unit))
                    if has_turn and n_steps >= 6:
                        p.append(make_m21_note(lower_step, lower_alt, lower_oct, unit))
                        p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], unit))
                    used = unit * n_steps
                    if rem_q > used:
                        p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q - used))
            else:
                n_obj = make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q)
                if ev.get("tie_start") and ev.get("tie_stop"):
                    n_obj.tie = m21.tie.Tie("continue")
                elif ev.get("tie_start"):
                    n_obj.tie = m21.tie.Tie("start")
                elif ev.get("tie_stop"):
                    n_obj.tie = m21.tie.Tie("stop")
                p.append(n_obj)
    return p


def export_expressive_midi(
    score_data: Dict,
    resolved: List[Dict],
    midi_path: Path,
    instrument_name: str,
    expand_repeats: bool = False,
) -> None:
    fifths = int(score_data.get("fifths", 0))
    tempo = int(score_data.get("tempo", 92))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))

    s = m21.stream.Score()
    if "parts" in score_data and score_data["parts"]:
        for pt in resolved:
            p = _render_part_to_m21(pt["measures"], fifths, beats, beat_type, tempo, instrument_name, expand_repeats=expand_repeats)
            s.insert(0, p)
    else:
        p = _render_part_to_m21(resolved, fifths, beats, beat_type, tempo, instrument_name, expand_repeats=expand_repeats)
        s.insert(0, p)
    s.write("midi", fp=str(midi_path))


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify JSON score and export MusicXML / Expressive MIDI / Reader Text")
    parser.add_argument("input_json", type=Path, help="Input structured JSON score")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory")
    parser.add_argument("--prefix", type=str, required=True, help="Output filename prefix")
    parser.add_argument("--instrument", type=str, default="flute", help="MIDI instrument (default: flute)")
    parser.add_argument(
        "--register-shift",
        type=int,
        default=None,
        help="Reader text register shift (default: 0 for piano/multi-part, -1 for flute)",
    )
    parser.add_argument("--expand-repeats", action="store_true", help="Expand repeat barlines in exported MIDI")
    args = parser.parse_args()

    score_data = json.loads(args.input_json.read_text(encoding="utf-8"))
    resolved, warnings = validate_and_resolve(score_data)
    if warnings:
        print("VALIDATION WARNINGS:")
        for w in warnings:
            print("  -", w)
        sys.exit(2)

    is_multi = "parts" in score_data and bool(score_data["parts"])
    is_piano_like = is_multi or args.instrument.lower() == "piano"
    register_shift = args.register_shift if args.register_shift is not None else (0 if is_piano_like else -1)
    m_count = len(resolved[0]["measures"]) if is_multi else len(resolved)
    print(f"VALIDATION PASSED: {len(resolved) if is_multi else 1} part(s), {m_count} measures, all beat totals exact!")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    xml_path = args.out_dir / f"{args.prefix}.musicxml"
    tree = build_musicxml(score_data, resolved)
    tree.write(str(xml_path), encoding="utf-8", xml_declaration=True)
    print("Wrote MusicXML:", xml_path)

    midi_path = args.out_dir / f"{args.prefix}-试听.mid"
    export_expressive_midi(
        score_data,
        resolved,
        midi_path,
        instrument_name=args.instrument,
        expand_repeats=args.expand_repeats,
    )
    print("Wrote Expressive MIDI:", midi_path)

    from v2_reader_text import convert_musicxml_v2

    xml_bytes = xml_path.read_bytes()

    # Edition 1: Strict Braille Music Standard (1-7组, RH top-down / LH bottom-up intervals, fingerings, dynamics, staccato)
    braille_strict = args.out_dir / f"{args.prefix}-盲文标准规范版.txt"
    braille_strict.write_text(
        convert_musicxml_v2(
            ET.fromstring(xml_bytes),
            register_mode="braille",
            pitch_style="solfege",
            edition="braille_strict",
        ),
        encoding="utf-8",
    )

    # Edition 2: Beginner Plain-Speech Zero-Loss Edition (zero interval math, explicit chord notes & octaves, all fingerings/dynamics/staccato)
    beginner_plain = args.out_dir / f"{args.prefix}-零基础傻瓜版.txt"
    beginner_plain.write_text(
        convert_musicxml_v2(
            ET.fromstring(xml_bytes),
            register_mode="braille" if is_piano_like else "register",
            register_shift=register_shift,
            pitch_style="solfege",
            edition="beginner_plain",
        ),
        encoding="utf-8",
    )

    # Keep legacy flute/number filenames for compatibility
    reg_label = "低中高音盲文规则版" if is_piano_like else "长笛低中高音盲文规则版"
    reg_solfege = args.out_dir / f"{args.prefix}-{reg_label}.txt"
    reg_solfege.write_text(
        convert_musicxml_v2(
            ET.fromstring(xml_bytes),
            register_mode="register",
            register_shift=register_shift,
            pitch_style="solfege",
            edition="braille_strict",
        ),
        encoding="utf-8",
    )

    reg_number = args.out_dir / f"{args.prefix}-读屏数字简洁版.txt"
    reg_number.write_text(
        convert_musicxml_v2(
            ET.fromstring(xml_bytes),
            register_mode="register",
            register_shift=register_shift,
            pitch_style="number",
            edition="braille_strict",
        ),
        encoding="utf-8",
    )

    print("ALL EXPORTS SUCCEEDED:")
    print("  MIDI:", midi_path)
    print("  Strict Braille Standard:", braille_strict)
    print("  Beginner Plain-Speech:", beginner_plain)
    print("  Register Solfege:", reg_solfege)
    print("  Number Compact:", reg_number)


if __name__ == "__main__":
    main()
