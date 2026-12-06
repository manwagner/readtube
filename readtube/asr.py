"""Local speech-to-text for sources without published captions (e.g. Instagram).

Runs NVIDIA Parakeet TDT 0.6B v3 (25 European languages, auto-detected)
through onnx-asr + onnxruntime. onnxruntime ships Microsoft-signed DLLs, so it
loads under Windows Smart App Control, unlike ctranslate2 (faster-whisper).

The model (~650 MB) is downloaded from Hugging Face on first use and cached.
"""

from __future__ import annotations

import sys
from typing import List

from .errors import SpeechToTextError
from .transcript import TranscriptSegment

DEFAULT_ASR_MODEL = "nemo-parakeet-tdt-0.6b-v3"
SAMPLE_RATE = 16000

INSTALL_HINT = "install speech-to-text support: pip install 'readtube[instagram]'"


def decode_audio(path: str, sample_rate: int = SAMPLE_RATE):
    """Decode any audio/video file to a mono float32 numpy array."""
    import av
    import numpy as np

    chunks = []
    with av.open(path) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe_file(
    path: str,
    video_id: str,
    model_name: str = DEFAULT_ASR_MODEL,
    verbose: bool = True,
) -> List[TranscriptSegment]:
    """Transcribe an audio file into timed segments. Raises on failure."""
    try:
        import av  # noqa: F401  (used by decode_audio)
        import onnx_asr
    except ImportError as e:
        raise SpeechToTextError("speech-to-text support is not installed", INSTALL_HINT) from e

    wav = decode_audio(path)
    if wav.size == 0:
        raise SpeechToTextError(f"no audio track in '{video_id}'")

    if verbose:
        print(f"  speech-to-text ({model_name}, first run downloads the model)...", file=sys.stderr)

    model = onnx_asr.load_model(model_name).with_vad(onnx_asr.load_vad("silero"))
    segments: List[TranscriptSegment] = []
    for seg in model.recognize(wav, sample_rate=SAMPLE_RATE):
        text = (seg.text or "").strip()
        if text:
            segments.append({
                "text": text,
                "start": float(seg.start),
                "duration": float(seg.end - seg.start),
            })
    if not segments:
        raise SpeechToTextError(
            f"no speech detected in '{video_id}'",
            "the clip may be music plus on-screen text only",
        )
    return segments
