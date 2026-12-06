"""On-screen text from a video's frames, for clips whose content is written
rather than spoken (music + captions, slides, game cards, recipes...).

Samples one frame per second, groups near-identical samples into scenes, and
runs OCR (RapidOCR on onnxruntime, offline) on one frame per scene. Lines that
repeat from the previous scene, or that sit on most scenes (watermarks,
channel handles), are dropped.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from .errors import SpeechToTextError

_LETTER_RE = re.compile(r"[^\W\d_]")
from .transcript import TranscriptSegment

SAMPLE_EVERY = 1.0        # seconds between sampled frames
SCENE_DIFF = 6.0          # mean abs grey-level difference (0-255) that starts a new scene
MAX_SCENES = 80           # cap OCR work on long clips (sampled evenly beyond this)
MIN_SCORE = 0.7           # OCR confidence below this is dropped
WATERMARK_SHARE = 0.5     # a line on at least this share of scenes is a watermark
WATERMARK_MIN_SCENES = 4  # ...judged only when there are enough scenes
THUMB_SIZE = (36, 64)     # grey thumbnail used to compare frames
MIN_LETTERS = 3           # drops jersey numbers, scoreboards, "EJ+"-style badges
LINE_SEP = " / "
ONSCREEN_PREFIX = "[on-screen] "

INSTALL_HINT = "install on-screen text support: pip install 'readtube[instagram]'"


def sample_frames(path: str, every: float = SAMPLE_EVERY) -> List[Tuple[float, Any]]:
    """Return [(seconds, PIL image)] for one frame every `every` seconds."""
    import av

    out: List[Tuple[float, Any]] = []
    with av.open(path) as container:
        if not container.streams.video:
            return out
        stream = container.streams.video[0]
        next_t = 0.0
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            t = float(frame.pts * stream.time_base)
            if t + 1e-6 >= next_t:
                out.append((t, frame.to_image()))
                next_t = t + every
    return out


def _thumb(img: Any):
    import numpy as np
    return np.asarray(img.convert("L").resize(THUMB_SIZE), dtype=np.float32)


def pick_scene_frames(
    frames: Sequence[Tuple[float, Any]],
    threshold: float = SCENE_DIFF,
    max_scenes: int = MAX_SCENES,
) -> List[Tuple[float, Any]]:
    """Group consecutive similar frames into scenes.

    Returns (scene start, middle frame) per scene: the middle frame skips
    fade-in/out, the start time is when the text appeared."""
    if not frames:
        return []
    scenes: List[List[Tuple[float, Any]]] = []
    ref = None
    for t, img in frames:
        th = _thumb(img)
        if ref is None or float(abs(th - ref).mean()) > threshold:
            scenes.append([])
            ref = th
        scenes[-1].append((t, img))
    picked = [(s[0][0], s[len(s) // 2][1]) for s in scenes]
    if len(picked) > max_scenes:
        step = len(picked) / max_scenes
        picked = [picked[int(i * step)] for i in range(max_scenes)]
    return picked


def _norm(line: str) -> str:
    return re.sub(r"\W+", "", line.casefold())


def clean_scene_lines(
    scenes: Sequence[Tuple[float, List[str]]],
) -> List[Tuple[float, List[str]]]:
    """Drop watermark lines and lines carried over from the previous scene."""
    counts: dict = {}
    for _, lines in scenes:
        for key in {_norm(l) for l in lines}:
            counts[key] = counts.get(key, 0) + 1
    watermarks = set()
    if len(scenes) >= WATERMARK_MIN_SCENES:
        watermarks = {k for k, n in counts.items() if n / len(scenes) >= WATERMARK_SHARE}

    out: List[Tuple[float, List[str]]] = []
    prev: set = set()
    for t, lines in scenes:
        keep, seen = [], set()
        for line in lines:
            key = _norm(line)
            if not key or key in watermarks or key in prev or key in seen:
                continue
            seen.add(key)
            keep.append(line.strip())
        prev = {_norm(l) for l in lines}
        if keep:
            out.append((t, keep))
    return out


def _load_engine():
    try:
        from rapidocr import RapidOCR
    except ImportError as e:
        raise SpeechToTextError("on-screen text support is not installed", INSTALL_HINT) from e
    logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    for h in logging.getLogger("RapidOCR").handlers:
        h.setLevel(logging.WARNING)
    return RapidOCR()


def ocr_lines(engine: Any, img: Any, min_score: float = MIN_SCORE) -> List[str]:
    """Text lines in reading order (RapidOCR already sorts them top to bottom)."""
    result = engine(img)
    txts: Iterable[str] = getattr(result, "txts", None) or ()
    scores: Iterable[float] = getattr(result, "scores", None) or ()
    return [t.strip() for t, s in zip(txts, scores) if s >= min_score and _letters(t) >= MIN_LETTERS]


def _letters(text: str) -> int:
    return len(_LETTER_RE.findall(text))


def read_onscreen_text(
    path: str,
    video_id: str,
    verbose: bool = True,
    engine: Optional[Any] = None,
) -> List[TranscriptSegment]:
    """OCR a video's on-screen text into timed segments (prefixed '[on-screen] ').

    Returns [] when the frames carry no readable text."""
    try:
        import av  # noqa: F401
    except ImportError as e:
        raise SpeechToTextError("on-screen text support is not installed", INSTALL_HINT) from e

    frames = sample_frames(path)
    if not frames:
        raise SpeechToTextError(f"no video track in '{video_id}'")
    picked = pick_scene_frames(frames)
    if verbose:
        print(f"  reading on-screen text ({len(picked)} scenes from {len(frames)} frames)...",
              file=sys.stderr)

    engine = engine or _load_engine()
    raw = [(t, ocr_lines(engine, img)) for t, img in picked]
    scenes = clean_scene_lines(raw)

    segments: List[TranscriptSegment] = []
    for i, (t, lines) in enumerate(scenes):
        end = scenes[i + 1][0] if i + 1 < len(scenes) else frames[-1][0] + SAMPLE_EVERY
        segments.append({
            "text": ONSCREEN_PREFIX + LINE_SEP.join(lines),
            "start": float(t),
            "duration": max(0.0, float(end - t)),
        })
    return segments
