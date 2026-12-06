# Changelog

## Unreleased

### Added
- **Instagram reels / posts as a source.** Instagram URLs (`/reel/`, `/reels/`, `/p/`, `/tv/`)
  are transcribed locally with NVIDIA Parakeet TDT 0.6B v3 (onnx-asr + onnxruntime) and
  then go through the same modes (`article`, `tldr`, `takeaways`, `transcript`).
  Install with `pip install 'readtube[instagram]'`.
- `--cookies-from-browser BROWSER`: read login cookies from a local browser. Without it,
  a login wall on Instagram triggers one automatic retry with Firefox cookies.
- Errors `LoginRequiredError` and `SpeechToTextError` (with "no speech detected" for
  music-only reels).

### Notes
- faster-whisper is not used: Windows Smart App Control blocks its ctranslate2 DLL.
  onnxruntime is Microsoft-signed and loads fine.
