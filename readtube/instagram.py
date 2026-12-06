"""Instagram Reels / posts: metadata + audio via yt-dlp, transcript via local ASR.

Instagram publishes no captions, so the transcript is produced by speech-to-text
(see asr.py). Most reels require a logged-in session: when the anonymous request
is refused, yt-dlp is retried with cookies from a local browser (Firefox by
default), which never sends a password anywhere.
"""

from __future__ import annotations

import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yt_dlp

from .errors import (
    LoginRequiredError,
    NetworkError,
    RateLimitError,
    SpeechToTextError,
    VideoNotFoundError,
)
from .transcript import TranscriptSegment, _format_ts
from .video import VideoInfo, _best_thumbnail

DEFAULT_COOKIES_BROWSER = "firefox"
AUDIO_FORMAT = "bestaudio/best"
# Video-only is enough for OCR; 1280 px covers a full-res reel.
VIDEO_FORMAT = "bestvideo[height<=1280]/best[height<=1280]/best"
FRAMES_MODES = ("auto", "on", "off")
ID_PREFIX = "ig_"

_IG_RE = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?instagram\.com/"
    r"(?:[A-Za-z0-9_.]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)

_LOGIN_MARKERS = ("login required", "rate-limit reached", "log in", "not logged in")


def is_instagram_url(url: str) -> bool:
    return bool(_IG_RE.match(url.strip()))


def shortcode(url: str) -> Optional[str]:
    m = _IG_RE.match(url.strip())
    return m.group(1) if m else None


def _is_login_error(error: Exception) -> bool:
    s = str(error).lower()
    return any(marker in s for marker in _LOGIN_MARKERS)


class _SilentLogger:
    """yt-dlp prints ERROR lines even with quiet=True; failures are still
    raised as exceptions and handled here, so the noise is dropped."""

    def debug(self, msg: str) -> None:
        pass

    warning = info = error = debug


def parse_browser_spec(spec: str) -> Tuple[str, Optional[str], Optional[str], Optional[str]]:
    """Parse yt-dlp's BROWSER[+KEYRING][:PROFILE][::CONTAINER] into its tuple form."""
    spec, _, container = spec.partition("::")
    browser, _, profile = spec.partition(":")
    browser, _, keyring = browser.partition("+")
    return (browser.strip().lower(), profile or None, keyring.upper() or None, container or None)


def _firefox_profile_dir(profile: Optional[str]) -> Optional[Path]:
    """The profile yt-dlp reads cookies from: the given one, else the one with
    the most recently written cookies.sqlite."""
    try:
        from yt_dlp.cookies import _firefox_browser_dirs
        roots = [Path(r) for r in _firefox_browser_dirs()]
    except Exception:
        return None
    if profile:
        if Path(profile).is_dir():
            return Path(profile)
        candidates = [d for r in roots for d in r.glob(f"*{profile}*") if d.is_dir()]
    else:
        candidates = [c.parent for r in roots if r.is_dir() for c in r.glob("*/cookies.sqlite")]
    candidates = [c for c in candidates if (c / "cookies.sqlite").exists()]
    if not candidates:
        return None
    return max(candidates, key=lambda d: (d / "cookies.sqlite").stat().st_mtime)


def _platform_token() -> str:
    if sys.platform == "win32":
        return "Windows NT 10.0; Win64; x64"
    if sys.platform == "darwin":
        return "Macintosh; Intel Mac OS X 10.15"
    return "X11; Linux x86_64"


def firefox_user_agent(profile: Optional[str] = None) -> Optional[str]:
    """User-Agent of the local Firefox whose cookies are used, so Instagram sees
    the session coming from the same browser that created it."""
    d = _firefox_profile_dir(profile)
    if d is None:
        return None
    try:
        text = (d / "compatibility.ini").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"^LastVersion=(\d+)\.", text, re.MULTILINE)
    if not m:
        return None
    major = m.group(1)
    return f"Mozilla/5.0 ({_platform_token()}; rv:{major}.0) Gecko/20100101 Firefox/{major}.0"


def _ydl_opts(cookies_browser: Optional[str], **extra: Any) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        **extra,
    }
    if cookies_browser:
        spec = parse_browser_spec(cookies_browser)
        opts["cookiesfrombrowser"] = spec
        if spec[0] == "firefox":
            ua = firefox_user_agent(spec[1])
            if ua:
                opts["http_headers"] = {"User-Agent": ua}
    return opts


def _with_cookie_fallback(
    url: str,
    action: Callable[[Optional[str]], Any],
    cookies_browser: Optional[str],
    verbose: bool,
) -> Tuple[Any, Optional[str]]:
    """Run action(cookies_browser) -> (result, browser that worked).

    If no browser was given and the anonymous attempt hits a login wall,
    retry once with DEFAULT_COOKIES_BROWSER."""
    try:
        return action(cookies_browser), cookies_browser
    except Exception as e:
        if not _is_login_error(e):
            raise _translate(url, e)
        if cookies_browser:
            raise LoginRequiredError(url, cookies_browser)
    if verbose:
        print(f"  login required, retrying with {DEFAULT_COOKIES_BROWSER} cookies...", file=sys.stderr)
    try:
        return action(DEFAULT_COOKIES_BROWSER), DEFAULT_COOKIES_BROWSER
    except Exception as e:
        if _is_login_error(e):
            raise LoginRequiredError(url, DEFAULT_COOKIES_BROWSER)
        raise _translate(url, e)


def _translate(url: str, e: Exception) -> Exception:
    if isinstance(e, (VideoNotFoundError, RateLimitError, NetworkError, LoginRequiredError)):
        return e
    s = str(e).lower()
    if "connection" in s or "timeout" in s or "network" in s:
        return NetworkError(str(e))
    return VideoNotFoundError(url, str(e))


def _entry_to_video_info(entry: dict, url: str) -> VideoInfo:
    code = entry.get("id") or shortcode(url) or "unknown"
    description = (entry.get("description") or "").strip()
    channel = entry.get("uploader") or entry.get("channel") or "Unknown"
    # yt-dlp titles reels "Video by <handle>"; the caption's first line says more.
    title = entry.get("title") or ""
    if description and (not title or title.lower().startswith("video by")):
        title = description.splitlines()[0][:120]
    return {
        "title": title or f"Instagram reel {code}",
        "video_id": f"{ID_PREFIX}{code}",
        "description": description,
        "channel": channel,
        "url": f"https://www.instagram.com/reel/{code}/",
        "thumbnail": _best_thumbnail(entry),
        "duration": int(entry.get("duration") or 0),
        "chapters": [],
    }


@dataclass
class InstagramMedia:
    """What the info step learned, reused by the download step so the
    logged-in API is hit once per reel instead of twice."""

    url: str
    browser: Optional[str]
    raw: Optional[dict] = field(default=None, repr=False)


def get_instagram_info(
    url: str,
    cookies_browser: Optional[str] = None,
    verbose: bool = True,
) -> Tuple[VideoInfo, InstagramMedia]:
    """Return (metadata, handle for downloading the audio)."""
    def action(browser: Optional[str]) -> dict:
        with yt_dlp.YoutubeDL(_ydl_opts(browser, format=AUDIO_FORMAT)) as ydl:
            result = ydl.extract_info(url, download=False)
        if not result:
            raise VideoNotFoundError(url)
        return result

    raw, browser = _with_cookie_fallback(url, action, cookies_browser, verbose)
    return _entry_to_video_info(raw, url), InstagramMedia(url, browser, raw)


def download_media(
    media: InstagramMedia,
    dest_dir: str,
    fmt: str = AUDIO_FORMAT,
    verbose: bool = True,
) -> str:
    """Download one stream (audio by default) into dest_dir.

    With the info dict from get_instagram_info, only the CDN is contacted:
    format selection reruns locally over the formats already listed."""
    outtmpl = str(Path(dest_dir) / "%(id)s.%(ext)s")

    if media.raw is not None:
        opts = _ydl_opts(media.browser, format=fmt, outtmpl=outtmpl)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.process_ie_result(dict(media.raw), download=True)
                return ydl.prepare_filename(info)
        except Exception:
            pass  # stale CDN URL or similar: re-extract below

    def action(browser: Optional[str]) -> str:
        opts = _ydl_opts(browser, format=fmt, outtmpl=outtmpl)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(media.url, download=True)
            return ydl.prepare_filename(info)

    path, _ = _with_cookie_fallback(media.url, action, media.browser, verbose)
    return path


def download_audio(media: InstagramMedia, dest_dir: str, verbose: bool = True) -> str:
    """Download the best audio-only stream (falls back to the full video)."""
    return download_media(media, dest_dir, AUDIO_FORMAT, verbose)


def _is_no_speech(error: Exception) -> bool:
    return "no speech detected" in str(error)


def get_instagram_segments(
    media: InstagramMedia,
    video_id: str,
    verbose: bool = True,
    frames: str = "auto",
) -> Tuple[List[TranscriptSegment], str]:
    """Return (segments, source), source being "asr", "ocr" or "asr+ocr".

    frames: "auto" reads on-screen text only when there is no speech,
    "on" always adds it to the speech, "off" never reads frames."""
    from .asr import transcribe_file
    from .onscreen import read_onscreen_text

    if frames not in FRAMES_MODES:
        raise ValueError(f"frames must be one of {FRAMES_MODES}, got {frames!r}")

    with tempfile.TemporaryDirectory(prefix="readtube-ig-") as tmp:
        if verbose:
            print("  downloading audio...", file=sys.stderr)
        audio_dir = Path(tmp) / "audio"
        audio_dir.mkdir()
        audio = download_media(media, str(audio_dir), AUDIO_FORMAT, verbose)
        try:
            speech = transcribe_file(audio, video_id, verbose=verbose)
        except SpeechToTextError as e:
            if frames == "off" or not _is_no_speech(e):
                raise
            speech = []
            if verbose:
                print("  no speech, reading the frames instead", file=sys.stderr)
        if frames == "off" or (frames == "auto" and speech):
            return speech, "asr"

        if verbose:
            print("  downloading video...", file=sys.stderr)
        video_dir = Path(tmp) / "video"
        video_dir.mkdir()
        video = download_media(media, str(video_dir), VIDEO_FORMAT, verbose)
        text = read_onscreen_text(video, video_id, verbose=verbose)

    if frames == "on":
        merged = sorted(speech + text, key=lambda s: s["start"])
        if not merged:
            raise SpeechToTextError(f"no speech or on-screen text in '{video_id}'")
        return merged, "asr+ocr"
    if not text:
        raise SpeechToTextError(
            f"no speech or on-screen text in '{video_id}'",
            "the clip seems to be music and images only",
        )
    return text, "ocr"


def segments_to_text(segments: List[TranscriptSegment], include_timestamps: bool = False) -> str:
    if include_timestamps:
        return "\n".join(f"[{_format_ts(s['start'])}] {s['text']}" for s in segments)
    return " ".join(s["text"] for s in segments).strip()
