# Changelog

## Unreleased

### Added
- **On-screen text from the frames** (`--frames auto|on|off`, Instagram). Reels
  without speech (music + captions, slides, game cards) are read with OCR
  (RapidOCR on onnxruntime) instead of failing with "no speech detected".
  `auto` (default) only reads frames when there is no speech, `on` merges
  on-screen text with the speech by time, `off` keeps the old behaviour.
  Frames are grouped into scenes so OCR runs once per scene; watermarks and
  carried-over lines are dropped. Lines are prefixed `[on-screen]`. New
  dependency in the `instagram` extra: `rapidocr>=3`.
- **Instagram reels / posts as a source.** Instagram URLs (`/reel/`, `/reels/`, `/p/`, `/tv/`)
  are transcribed locally with NVIDIA Parakeet TDT 0.6B v3 (onnx-asr + onnxruntime) and
  then go through the same modes (`article`, `tldr`, `takeaways`, `transcript`).
  Install with `pip install 'readtube[instagram]'`.
- `--cookies-from-browser BROWSER`: read login cookies from a local browser. Without it,
  a login wall on Instagram triggers one automatic retry with Firefox cookies.
- Errors `LoginRequiredError` and `SpeechToTextError` (with "no speech detected" for
  music-only reels).

### Changed (Instagram session safety)
- One logged-in API request per reel instead of two: the download reuses the
  metadata response and only contacts the CDN (falls back to re-extracting if
  the CDN URL went stale). Batch mode no longer fetches metadata twice per URL.
- With Firefox cookies, requests use that Firefox's User-Agent (version from the
  profile's `compatibility.ini`), instead of yt-dlp's default Chrome one.
- `readtube batch` pauses a random 20-40 s between Instagram URLs.
- Reading frames downloads the video from the CDN, reusing the same metadata
  response: still one logged-in request per reel.

### Fixed
- `--cookies-from-browser` now accepts yt-dlp's full syntax
  (`BROWSER[+KEYRING][:PROFILE][::CONTAINER]`), e.g. `firefox:Secundaria`.

### Notes
- faster-whisper is not used: Windows Smart App Control blocks its ctranslate2 DLL.
  onnxruntime is Microsoft-signed and loads fine.
