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
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yt_dlp

from .errors import (
    LoginRequiredError,
    NetworkError,
    RateLimitError,
    VideoNotFoundError,
)
from .transcript import TranscriptSegment, _format_ts
from .video import VideoInfo, _best_thumbnail

DEFAULT_COOKIES_BROWSER = "firefox"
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


def _ydl_opts(cookies_browser: Optional[str], **extra: Any) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        **extra,
    }
    if cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)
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


def get_instagram_info(
    url: str,
    cookies_browser: Optional[str] = None,
    verbose: bool = True,
) -> Tuple[VideoInfo, Optional[str]]:
    """Return (metadata, browser whose cookies worked or None)."""
    def action(browser: Optional[str]) -> VideoInfo:
        with yt_dlp.YoutubeDL(_ydl_opts(browser)) as ydl:
            result = ydl.extract_info(url, download=False)
        if not result:
            raise VideoNotFoundError(url)
        return _entry_to_video_info(result, url)

    return _with_cookie_fallback(url, action, cookies_browser, verbose)


def download_audio(
    url: str,
    dest_dir: str,
    cookies_browser: Optional[str] = None,
    verbose: bool = True,
) -> str:
    """Download the best audio-only stream (falls back to the full video)."""
    def action(browser: Optional[str]) -> str:
        opts = _ydl_opts(
            browser,
            format="bestaudio/best",
            outtmpl=str(Path(dest_dir) / "%(id)s.%(ext)s"),
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info)

    path, _ = _with_cookie_fallback(url, action, cookies_browser, verbose)
    return path


def get_instagram_segments(
    url: str,
    video_id: str,
    cookies_browser: Optional[str] = None,
    verbose: bool = True,
) -> List[TranscriptSegment]:
    from .asr import transcribe_file

    with tempfile.TemporaryDirectory(prefix="readtube-ig-") as tmp:
        if verbose:
            print("  downloading audio...", file=sys.stderr)
        path = download_audio(url, tmp, cookies_browser, verbose)
        return transcribe_file(path, video_id, verbose=verbose)


def segments_to_text(segments: List[TranscriptSegment], include_timestamps: bool = False) -> str:
    if include_timestamps:
        return "\n".join(f"[{_format_ts(s['start'])}] {s['text']}" for s in segments)
    return " ".join(s["text"] for s in segments).strip()
