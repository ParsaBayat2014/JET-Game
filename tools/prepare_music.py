"""Generate missing JET music and validate portable audio properties."""
from pathlib import Path
import hashlib
import importlib.util
import json
import math
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "app/src/main/assets"
CATALOG = ASSETS / "content/catalog.json"
SAMPLE_RATE = 44100


def inspect_track(path, expected_duration):
    if not path.is_file():
        return None, "missing"
    try:
        with wave.open(str(path), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (2, 2, SAMPLE_RATE):
                return None, "expected stereo 16-bit PCM at 44.1 kHz"
            frames = audio.getnframes()
            duration = frames / SAMPLE_RATE
            if abs(duration - expected_duration) >= 1 / SAMPLE_RATE:
                return None, f"duration {duration:.6f}s, expected {expected_duration:.6f}s"

            peak = 0.0
            squares = 0.0
            sums = np.zeros(2, dtype=np.float64)
            sample_count = 0
            frame_count = 0
            first = last = None
            while raw := audio.readframes(SAMPLE_RATE):
                samples = np.frombuffer(raw, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32768.0
                if first is None:
                    first = samples[0].copy()
                last = samples[-1].copy()
                peak = max(peak, float(np.max(np.abs(samples))))
                squares += float(np.sum(samples * samples))
                sums += samples.sum(axis=0)
                sample_count += samples.size
                frame_count += len(samples)
    except (OSError, EOFError, wave.Error, ValueError) as exc:
        return None, f"invalid WAV: {exc}"

    if not sample_count or first is None:
        return None, "empty audio"
    rms = math.sqrt(squares / sample_count)
    dc = float(np.max(np.abs(sums / frame_count)))
    loop_delta = float(np.max(np.abs(last - first)))
    if not 0.05 < rms < 0.12:
        return None, f"RMS out of range: {rms:.5f}"
    if peak >= 0.75:
        return None, f"peak too high: {peak:.5f}"
    if dc >= 0.002:
        return None, f"DC offset too high: {dc:.6f}"
    if loop_delta >= 0.012:
        return None, f"loop boundary discontinuity: {loop_delta:.5f}"
    return hashlib.sha256(path.read_bytes()).hexdigest(), None


def validate_all():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    if len(catalog.get("tracks", [])) != 12:
        return ["catalog must define exactly 12 tracks"]
    errors = []
    digests = set()
    for track in catalog["tracks"]:
        path = ASSETS / track["path"]
        digest, error = inspect_track(path, float(track["duration_seconds"]))
        if error:
            errors.append(f"{path.name}: {error}")
        elif digest in digests:
            errors.append(f"{path.name}: duplicate soundtrack content")
        else:
            digests.add(digest)
    return errors


if errors := validate_all():
    try:
        spec = importlib.util.spec_from_file_location("jet_content", ROOT / "tools/generate_expansion_content.py")
        content = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(content)
    except ModuleNotFoundError as exc:
        raise SystemExit("Install generation dependencies: python -m pip install -r tools/requirements-content.txt") from exc
    content.generate_music()
    errors = validate_all()

if errors:
    raise SystemExit("Soundtrack validation failed:\n" + "\n".join(errors))
print("PASS: all 12 tracks are distinct stereo PCM with expected duration, safe level, low DC offset, and continuous loop boundaries.")
