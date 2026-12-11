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
        return base * Fraction(3, 2)
    if dots == 2:
        return base * Fraction(7, 4)
    return base


def validate_and_resolve(score_data: Dict) -> Tuple[List[Dict], List[str]]:
    fifths = int(score_data.get("fifths", 0))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))
    expected_quarters = Fraction(beats * 4, beat_type)
    base_key = key_signature_alters(fifths)

    warnings: List[str] = []
    resolved_measures: List[Dict] = []

    for m in score_data["measures"]:
        m_num = m["number"]
        allow_incomplete = bool(m.get("pickup") or m.get("incomplete"))
        measure_alters: Dict[Tuple[str, int], int] = {}
        total_q = Fraction(0, 1)
        resolved_events: List[Dict] = []

        for ev in m["events"]:
            q = event_duration_quarters(ev)
            total_q += q
            rec = dict(ev)
            rec["quarters"] = q
            rec["duration_ticks"] = int(q * DIVISIONS)

            if not ev.get("rest"):
                step, explicit, octave = parse_pitch_token(ev["pitch"])
                if explicit is not None:
                    alter = explicit
                    # Standard notation: explicit accidental applies to same step+octave for rest of measure
                    # (including when first introduced on a grace note / appoggiatura!)
                    measure_alters[(step, octave)] = alter
                else:
                    if (step, octave) in measure_alters:
                        alter = measure_alters[(step, octave)]
                    else:
                        alter = base_key[step]
                rec["step"] = step
                rec["alter"] = alter
                rec["octave"] = octave
            resolved_events.append(rec)

        if not allow_incomplete and total_q != expected_quarters:
            warnings.append(
                f"Measure {m_num}: total duration {float(total_q)} quarters != expected {float(expected_quarters)}"
            )

        resolved_measures.append(
            {
                "number": m_num,
                "total_quarters": float(total_q),
                "events": resolved_events,
            }
        )

    return resolved_measures, warnings


def build_musicxml(score_data: Dict, resolved_measures: List[Dict]) -> ET.ElementTree:
    root = ET.Element("score-partwise", version="3.1")
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = score_data.get("title", "Score")

    part_list = ET.SubElement(root, "part-list")
    sp = ET.SubElement(part_list, "score-part", id="P1")
    ET.SubElement(sp, "part-name").text = score_data.get("part_name", "Flute")

    part = ET.SubElement(root, "part", id="P1")
    fifths = int(score_data.get("fifths", 0))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))
    tempo = int(score_data.get("tempo", 92))
    clef = score_data.get("clef", "treble")

    for idx, m in enumerate(resolved_measures):
        m_el = ET.SubElement(part, "measure", number=str(m["number"]))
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

            direction = ET.SubElement(m_el, "direction", placement="above")
            dt = ET.SubElement(direction, "direction-type")
            metro = ET.SubElement(dt, "metronome")
            ET.SubElement(metro, "beat-unit").text = "quarter"
            ET.SubElement(metro, "per-minute").text = str(tempo)
            ET.SubElement(direction, "sound", tempo=str(tempo))

        for ev in m["events"]:
            n_el = ET.SubElement(m_el, "note")
            grace_val = ev.get("grace")
            if grace_val:
                if grace_val == "appoggiatura":
                    ET.SubElement(n_el, "grace", slash="no")
                else:
                    ET.SubElement(n_el, "grace", slash="yes")

            if ev.get("rest"):
                ET.SubElement(n_el, "rest")
            else:
                p_el = ET.SubElement(n_el, "pitch")
                ET.SubElement(p_el, "step").text = ev["step"]
                if ev["alter"] != 0:
                    ET.SubElement(p_el, "alter").text = str(ev["alter"])
                ET.SubElement(p_el, "octave").text = str(ev["octave"])

            if not grace_val:
                ET.SubElement(n_el, "duration").text = str(ev["duration_ticks"])

            ET.SubElement(n_el, "type").text = ev["type"]
            for _ in range(int(ev.get("dots", 0))):
                ET.SubElement(n_el, "dot")

            has_notations = ev.get("slur_start") or ev.get("slur_stop") or ev.get("trill")
            if has_notations:
                notations = ET.SubElement(n_el, "notations")
                if ev.get("slur_start"):
                    ET.SubElement(notations, "slur", type="start", number="1")
                if ev.get("slur_stop"):
                    ET.SubElement(notations, "slur", type="stop", number="1")
                if ev.get("trill"):
                    orn = ET.SubElement(notations, "ornaments")
                    ET.SubElement(orn, "trill-mark")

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


def export_expressive_midi(score_data: Dict, resolved_measures: List[Dict], midi_path: Path, instrument_name: str) -> None:
    """
    Renders musically realized MIDI:
    - Unslashed appoggiatura ("appoggiatura") steals half of an undotted principal note (or 1/3 of dotted),
      e.g. appoggiatura D6 + C6(8th) -> D6(16th) + C6(16th) = exact classical Mozart execution!
    - Slashed grace ("acciaccatura" / true) plays as a crisp 32nd-note ornament stealing 1/8 beat.
    - Trill ("trill": true) alternates upper diatonic neighbor & main note in classical 32nd/16th speed,
      adding a 2-note Nachschlag closing turn (lower-neighbor, main-note) when "trill_turn" is true.
    """
    fifths = int(score_data.get("fifths", 0))
    base_key = key_signature_alters(fifths)
    tempo = int(score_data.get("tempo", 92))
    beats = int(score_data.get("beats", 4))
    beat_type = int(score_data.get("beat_type", 4))

    s = m21.stream.Score()
    p = m21.stream.Part()
    if instrument_name.lower() == "flute":
        p.insert(0, m21.instrument.Flute())
    elif instrument_name.lower() == "piano":
        p.insert(0, m21.instrument.Piano())
    else:
        p.insert(0, m21.instrument.Flute())

    p.insert(0, m21.tempo.MetronomeMark(number=tempo))
    p.insert(0, m21.meter.TimeSignature(f"{beats}/{beat_type}"))
    p.insert(0, m21.key.KeySignature(fifths))

    for m in resolved_measures:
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

            # Realize any pending grace note(s) before this principal note
            rem_q = q
            if pending_graces:
                g = pending_graces[-1]
                pending_graces.clear()
                if g.get("grace") == "appoggiatura":
                    # Classical Mozart rule:
                    # - before undotted note: steals 1/2 (e.g. 8th -> 16th+16th; quarter -> 8th+8th)
                    # - before dotted note: steals 1/3 (e.g. dotted quarter 1.5 -> 8th 0.5 + quarter 1.0)
                    # Optional explicit override via "steal_quarters"
                    if "steal_quarters" in g:
                        steal = Fraction(str(g["steal_quarters"]))
                    elif int(ev.get("dots", 0)) == 1:
                        steal = q * Fraction(1, 3)
                    else:
                        steal = q * Fraction(1, 2)
                    # Cap appoggiatura steal so very long notes still stay musical unless overridden
                    if steal >= rem_q:
                        steal = rem_q * Fraction(1, 2)
                    p.append(make_m21_note(g["step"], g["alter"], g["octave"], steal))
                    rem_q -= steal
                else:
                    # Short slashed acciaccatura: crisp 32nd-note ornament
                    steal = min(Fraction(1, 8), rem_q * Fraction(1, 4))
                    p.append(make_m21_note(g["step"], g["alter"], g["octave"], steal))
                    rem_q -= steal

            # Realize trill if marked
            if ev.get("trill"):
                upper_step, upper_alt, upper_oct = diatonic_neighbor(ev["step"], ev["octave"], +1, base_key)
                lower_step, lower_alt, lower_oct = diatonic_neighbor(ev["step"], ev["octave"], -1, base_key)
                # Classical trill speed: 32nd notes (1/8 quarter = 0.125 beat) for quarters/halves
                unit = Fraction(1, 8)
                n_steps = int(rem_q / unit)
                if n_steps < 4:
                    p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q))
                else:
                    has_turn = bool(ev.get("trill_turn", True))
                    # Classical Mozart trill starts on upper neighbor!
                    # If trill_turn=True, last 2 steps are (lower_neighbor, main_note) Nachschlag!
                    main_steps = n_steps - 2 if (has_turn and n_steps >= 6) else n_steps
                    for k in range(main_steps):
                        if k % 2 == 0:
                            p.append(make_m21_note(upper_step, upper_alt, upper_oct, unit))
                        else:
                            p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], unit))
                    if has_turn and n_steps >= 6:
                        p.append(make_m21_note(lower_step, lower_alt, lower_oct, unit))
                        p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], unit))
                    # Absorb any tiny rounding remainder if non-multiple
                    used = unit * n_steps
                    if rem_q > used:
                        p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q - used))
            else:
                p.append(make_m21_note(ev["step"], ev["alter"], ev["octave"], rem_q))

    s.insert(0, p)
    s.write("midi", fp=str(midi_path))


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify JSON score and export MusicXML / Expressive MIDI / Reader Text")
    parser.add_argument("input_json", type=Path, help="Input structured JSON score")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory")
    parser.add_argument("--prefix", type=str, required=True, help="Output filename prefix")
    parser.add_argument("--instrument", type=str, default="flute", help="MIDI instrument (default: flute)")
    parser.add_argument("--register-shift", type=int, default=-1, help="Reader text register shift (default: -1)")
    args = parser.parse_args()

    score_data = json.loads(args.input_json.read_text(encoding="utf-8"))
    resolved, warnings = validate_and_resolve(score_data)
    if warnings:
        print("VALIDATION WARNINGS:")
        for w in warnings:
            print("  -", w)
        sys.exit(2)

    print(f"VALIDATION PASSED: {len(resolved)} measures, all beat totals exact!")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    xml_path = args.out_dir / f"{args.prefix}.musicxml"
    tree = build_musicxml(score_data, resolved)
    tree.write(str(xml_path), encoding="utf-8", xml_declaration=True)
    print("Wrote MusicXML:", xml_path)

    midi_path = args.out_dir / f"{args.prefix}-试听.mid"
    export_expressive_midi(score_data, resolved, midi_path, instrument_name=args.instrument)
    print("Wrote Expressive MIDI:", midi_path)

    from v2_reader_text import convert_musicxml_v2

    xml_root_reg = ET.fromstring(xml_path.read_bytes())
    reg_solfege = args.out_dir / f"{args.prefix}-长笛低中高音盲文规则版.txt"
    reg_solfege.write_text(
        convert_musicxml_v2(
            xml_root_reg,
            register_mode="register",
            register_shift=args.register_shift,
            pitch_style="solfege",
        ),
        encoding="utf-8",
    )

    xml_root_num = ET.fromstring(xml_path.read_bytes())
    reg_number = args.out_dir / f"{args.prefix}-读屏数字简洁版.txt"
    reg_number.write_text(
        convert_musicxml_v2(
            xml_root_num,
            register_mode="register",
            register_shift=args.register_shift,
            pitch_style="number",
        ),
        encoding="utf-8",
    )

    xml_root_br = ET.fromstring(xml_path.read_bytes())
    braille_solfege = args.out_dir / f"{args.prefix}-盲文标准音组版.txt"
    braille_solfege.write_text(
        convert_musicxml_v2(
            xml_root_br,
            register_mode="braille",
            pitch_style="solfege",
        ),
        encoding="utf-8",
    )

    print("ALL EXPORTS SUCCEEDED:")
    print("  MIDI:", midi_path)
    print("  Flute/Braille-Rule Solfege:", reg_solfege)
    print("  Number Compact:", reg_number)
    print("  Standard Braille Octave:", braille_solfege)


if __name__ == "__main__":
    main()
