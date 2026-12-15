"""Free Chinese speech for the deck: Microsoft Edge neural voices via edge-tts.

Audio files are cached in ``data/generated/audio/`` (git-ignored) and named by
a hash of voice, rate and text, so rebuilds reuse existing files and produce
stable names inside the ``.apkg``.

Edge TTS adds about a second of near-silent frames at the end of every file.
``trim_trailing_silence`` cuts those MP3 frames off at frame boundaries, without
re-encoding, so the speech itself stays bit-identical.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from .core import ROOT

AUDIO_DIR = ROOT / "data" / "generated" / "audio"

VOICE = "zh-CN-XiaoxiaoNeural"
WORD_RATE = "+0%"
SENTENCE_RATE = "-10%"

CONCURRENCY = 8
RETRIES = 3

# Short pause between the word and the sentence on the back of the card.
PAUSE_SECONDS = 0.65
SILENCE_NAME = "tts_silence.mp3"

# edge-tts output: MPEG-2 Layer III, 24 kHz mono, 48 kbps, 576 samples / 144 bytes per frame.
MP3_FRAME_SAMPLES = 576
MP3_FRAME_BYTES = 144
TRIM_THRESHOLD_DB = -60.0
TRIM_MARGIN_FRAMES = 3


def _silent_mp3(seconds: float) -> bytes:
    """Build a silent MP3: MPEG-1 Layer III, 44.1 kHz, 128 kbps, stereo."""
    frame = bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)  # 417-byte frame
    frame_ms = 1152 / 44100
    return frame * max(1, round(seconds / frame_ms))


def ensure_silence(audio_dir: Path = AUDIO_DIR, seconds: float = PAUSE_SECONDS) -> Path:
    """Return the cached silent mp3 used as a pause between word and sentence."""
    audio_dir = Path(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    path = audio_dir / SILENCE_NAME
    data = _silent_mp3(seconds)
    if not path.exists() or path.stat().st_size != len(data):
        path.write_bytes(data)
    return path


def audio_filename(text: str, voice: str = VOICE, rate: str = "+0%") -> str:
    key = f"{voice}|{rate}|{text}".encode("utf-8")
    return f"tts_{hashlib.sha1(key).hexdigest()[:16]}.mp3"


def trim_trailing_silence(
    path: Path,
    threshold_db: float = TRIM_THRESHOLD_DB,
    margin_frames: int = TRIM_MARGIN_FRAMES,
) -> bool:
    """Drop trailing near-silent MP3 frames without re-encoding the audio.

    Returns True when the file was shortened.
    """
    import numpy as np
    import soundfile as sf

    path = Path(path)
    size = path.stat().st_size
    data, rate = sf.read(str(path), dtype="float32")
    if rate != 24000 or data.ndim != 1:
        return False
    frames = len(data) // MP3_FRAME_SAMPLES
    if frames == 0 or size != frames * MP3_FRAME_BYTES:
        return False
    peaks = np.abs(data[: frames * MP3_FRAME_SAMPLES]).reshape(frames, MP3_FRAME_SAMPLES).max(axis=1)
    loud = np.flatnonzero(peaks > 10 ** (threshold_db / 20.0))
    if loud.size == 0:
        return False
    keep = min(frames, int(loud[-1]) + 1 + margin_frames)
    if keep >= frames:
        return False
    tmp = path.with_name(path.name + ".trim")
    tmp.write_bytes(path.read_bytes()[: keep * MP3_FRAME_BYTES])
    tmp.replace(path)
    return True


async def _synthesize(text: str, path: Path, voice: str, rate: str) -> None:
    import edge_tts

    last_error: Exception | None = None
    for _ in range(RETRIES):
        try:
            await edge_tts.Communicate(text, voice, rate=rate).save(str(path))
            if path.exists() and path.stat().st_size > 0:
                return
        except Exception as exc:  # network errors, service limits
            last_error = exc
            await asyncio.sleep(1.0)
    raise RuntimeError(f"TTS failed for {text!r}: {last_error}")


def generate_audio(
    jobs: list[tuple[str, str]],
    audio_dir: Path = AUDIO_DIR,
    voice: str = VOICE,
) -> dict[tuple[str, str], Path]:
    """Synthesize ``(text, rate)`` jobs into mp3 files, skipping cached ones.

    Returns a mapping ``(text, rate) -> path``. Raises RuntimeError if any
    file cannot be generated.
    """
    audio_dir = Path(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)

    result: dict[tuple[str, str], Path] = {}
    missing: list[tuple[str, str, Path]] = []
    for text, rate in dict.fromkeys(jobs):
        path = audio_dir / audio_filename(text, voice, rate)
        result[(text, rate)] = path
        if not path.exists() or path.stat().st_size == 0:
            missing.append((text, rate, path))

    if not missing:
        return result

    async def run() -> None:
        semaphore = asyncio.Semaphore(CONCURRENCY)

        async def one(text: str, rate: str, path: Path) -> None:
            async with semaphore:
                tmp = path.with_name(path.name + ".part")
                await _synthesize(text, tmp, voice, rate)
                trim_trailing_silence(tmp)
                tmp.replace(path)

        await asyncio.gather(*(one(t, r, p) for t, r, p in missing))

    asyncio.run(run())
    return result
