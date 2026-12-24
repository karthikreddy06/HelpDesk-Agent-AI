"""Fetch the pinned local speech models into a shared runtime volume."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.request import urlretrieve

from faster_whisper import WhisperModel

PIPER_BASE = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "en/en_US/lessac/medium/"
)
PIPER_FILES = ("en_US-lessac-medium.onnx", "en_US-lessac-medium.onnx.json")


def main() -> None:
    root = Path(os.environ.get("VOICE_MODEL_ROOT", "/models/voice"))
    whisper_dir = root / "whisper"
    piper_dir = root / "piper"
    whisper_dir.mkdir(parents=True, exist_ok=True)
    piper_dir.mkdir(parents=True, exist_ok=True)

    WhisperModel("base.en", device="cpu", compute_type="int8", download_root=str(whisper_dir))
    for name in PIPER_FILES:
        target = piper_dir / name
        if target.is_file() and target.stat().st_size > 0:
            continue
        temporary = target.with_name(target.name + ".download")
        try:
            urlretrieve(PIPER_BASE + name, temporary)
            if temporary.stat().st_size == 0:
                raise RuntimeError(f"Downloaded voice file is empty: {name}")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    print("Whisper base.en and Piper en_US-lessac-medium are ready.")


if __name__ == "__main__":
    main()
