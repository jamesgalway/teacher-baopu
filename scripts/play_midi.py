#!/usr/bin/env python3
"""Silent background MIDI player via Windows winmm MCI (no UI window, no focus steal)."""

from __future__ import annotations

import ctypes
import shutil
import sys
import tempfile
from pathlib import Path

winmm = ctypes.windll.winmm


def mci(cmd: str) -> str:
    buf = ctypes.create_unicode_buffer(512)
    err = winmm.mciSendStringW(cmd, buf, 512, 0)
    if err != 0:
        ebuf = ctypes.create_unicode_buffer(512)
        winmm.mciGetErrorStringW(err, ebuf, 512)
        raise RuntimeError(f"MCI error {err}: {ebuf.value} (cmd={cmd})")
    return buf.value


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: play_midi.py <midi_path>")
        sys.exit(1)
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"File not found: {src}")
        sys.exit(1)

    tmp_dir = Path(tempfile.gettempdir()) / "score_midi_play"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_mid = tmp_dir / "clip.mid"
    shutil.copy2(src, tmp_mid)

    alias = "score_clip"
    try:
        try:
            mci(f"close {alias}")
        except Exception:
            pass
        mci(f'open "{tmp_mid}" type sequencer alias {alias}')
        mci(f"set {alias} time format milliseconds")
        length_ms = int(mci(f"status {alias} length") or "0")
        print(f"PLAYING: {src.name} ({length_ms / 1000.0:.1f}s)", flush=True)
        mci(f"play {alias} wait")
        print("FINISHED", flush=True)
    finally:
        try:
            mci(f"close {alias}")
        except Exception:
            pass


if __name__ == "__main__":
    main()
