# Readtube

Turn YouTube videos and Instagram reels into articles you actually want to read.

Readtube fetches transcripts from YouTube videos and transforms them into
polished, well-structured articles using any LLM. Local-first, Unix-native,
zero accounts required.

```bash
$ readtube "https://youtube.com/watch?v=VIDEO_ID"
# The Art of Doing Science and Engineering

Richard Hamming's legendary lecture series at the Naval Postgraduate School...
```

## Install

```bash
# Minimal (Ollama + markdown output)
pip install git+https://github.com/unbalancedparentheses/readtube.git

# With EPUB support
pip install "readtube[epub] @ git+https://github.com/unbalancedparentheses/readtube.git"

# With Claude API
pip install "readtube[claude] @ git+https://github.com/unbalancedparentheses/readtube.git"

# With Instagram reels (local speech-to-text + on-screen text)
pip install "readtube[instagram] @ git+https://github.com/unbalancedparentheses/readtube.git"

# Everything
pip install "readtube[all] @ git+https://github.com/unbalancedparentheses/readtube.git"
```

**Requirements:** Python 3.10+ and [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Quick Start

```bash
# Article to terminal (streams in real time)
readtube "https://youtube.com/watch?v=VIDEO_ID"

# Save as EPUB for your e-reader
readtube "https://youtube.com/watch?v=VIDEO_ID" -o article.epub

# Quick summary
readtube "https://youtube.com/watch?v=VIDEO_ID" --mode tldr

# Key takeaways
readtube "https://youtube.com/watch?v=VIDEO_ID" --mode takeaways

# Just the transcript, no LLM needed
readtube "https://youtube.com/watch?v=VIDEO_ID" --mode transcript
```

## Output Modes

| Mode | What you get |
|------|-------------|
| `article` | Full magazine-style article with headings and sections (default) |
| `tldr` | 3-5 bullet points capturing the key ideas |
| `takeaways` | Structured list grouped by topic with specific claims and data |
| `transcript` | Cleaned transcript — no LLM required |

## Output Formats

| Format | Command | Notes |
|--------|---------|-------|
| Markdown | `readtube URL` | Default, streams to stdout |
| Markdown file | `readtube URL -o article.md` | |
| EPUB | `readtube URL -o article.epub` | Requires `readtube[epub]` |
| PDF | `readtube URL -o article.pdf` | Requires `readtube[pdf]` |
| HTML | `readtube URL -o article.html` | Standalone with embedded CSS |

## LLM Backends

Readtube supports three backends. It auto-detects which one to use:

| Backend | Setup | Best for |
|---------|-------|----------|
| **Ollama** | [Install Ollama](https://ollama.ai), run `ollama serve` | Free, private, local |
| **Claude** | Set `ANTHROPIC_API_KEY` | Best quality |
| **OpenAI** | Set `OPENAI_API_KEY` | GPT models |

**Auto-detection order:** Ollama running locally → `ANTHROPIC_API_KEY` set → `OPENAI_API_KEY` set.

Override with flags:

```bash
readtube URL --backend claude --model claude-sonnet-4-20250514
readtube URL --backend ollama --model llama3.2
readtube URL --backend openai --model gpt-4o
```

## Features

### Timestamps

Link every key point back to the exact moment in the video:

```bash
readtube URL --timestamps
```

Produces:

```markdown
Neural networks learn through backpropagation [4:32](https://youtube.com/watch?v=xxx&t=272),
adjusting weights layer by layer...
```

### Chapter-Aware Articles

When a video has chapters, readtube uses them as article sections:

```bash
readtube URL --chapters
```

### Playlists

```bash
readtube playlist "https://youtube.com/playlist?list=PLxxx" -o ./articles/
readtube playlist "https://youtube.com/playlist?list=PLxxx" --max 10
```

### Batch Processing

```bash
# urls.txt: one URL per line, # comments, blank lines ignored
readtube batch urls.txt -o ./articles/
```

### Instagram Reels

Instagram publishes no captions, so readtube transcribes the audio locally, and
reads the text written on screen when there is no speech:

```bash
readtube "https://www.instagram.com/reel/SHORTCODE/"                  # article
readtube "https://www.instagram.com/reel/SHORTCODE/" --mode transcript
readtube "https://www.instagram.com/reel/SHORTCODE/" --cookies-from-browser chrome
readtube "https://www.instagram.com/reel/SHORTCODE/" --frames on       # speech + on-screen text
```

- **Speech-to-text:** NVIDIA Parakeet TDT 0.6B v3 via [onnx-asr](https://github.com/istupakov/onnx-asr)
  on onnxruntime. Runs on CPU (a 60 s reel takes ~25 s), and detects the language
  automatically (25 European languages), so `--lang` is ignored. The model
  (~650 MB) is downloaded from Hugging Face on first use.
- **Login:** most reels need a logged-in session. If the anonymous request is
  refused, readtube retries with your Firefox cookies; pass
  `--cookies-from-browser <browser>` to use another browser, or
  `firefox:<profile>` for a specific Firefox profile (e.g. a secondary account).
  No password is ever asked for.
- **Session safety:** your account is only touched by one API request per reel
  (the audio comes from the CDN, reusing that response). With Firefox cookies,
  requests carry your Firefox's own User-Agent (version read from the profile),
  so the session is not seen coming from a different browser. `readtube batch`
  waits a random 20-40 s between reels (time spent transcribing counts toward it).
- **On-screen text (`--frames`):** reels that are music plus captions, slides or
  cards are read with OCR ([RapidOCR](https://github.com/RapidAI/RapidOCR) on
  onnxruntime, offline). One frame per second is sampled, near-identical frames
  are grouped into scenes, and one frame per scene is read; watermarks and lines
  carried over from the previous scene are dropped. Lines come out prefixed
  `[on-screen]`. `--frames auto` (default) reads frames only when there is no
  speech; `on` adds them to the speech (burned-in subtitles also fix names the
  speech model misheard); `off` never reads them. OCR takes ~2 s per scene, so
  a 60 s reel with constant cuts takes ~2 min. The video is downloaded from the
  CDN only when frames are read: no extra request to your account.
- **Limits:** text that is only in images (no letters) or charts is not
  described. SponsorBlock and timestamp links are YouTube-only (`--timestamps`
  still prints `[m:ss]` markers).
- **Windows Smart App Control:** onnxruntime's DLLs are Microsoft-signed and
  load fine; faster-whisper's ctranslate2 is blocked, which is why it is not used.
  SAC also blocks the pip-generated `readtube.exe` launcher: run
  `python -m readtube` instead.

### Transcript Mode (No LLM)

Fetch and clean transcripts without any LLM:

```bash
readtube URL --mode transcript              # to stdout
readtube URL --mode transcript | wc -w      # word count
readtube URL --mode transcript | llm "summarize this"  # pipe to another tool
```

## Configuration

```bash
readtube config --init   # create default config
readtube config          # show current config
```

Config lives at `~/.config/readtube/config.toml`:

```toml
[llm]
backend = "ollama"           # ollama | claude | openai
model = "llama3.2"
# api_key_env = "ANTHROPIC_API_KEY"  # env var name, never the key itself

[output]
default_format = "md"        # md | epub | pdf | html
default_mode = "article"     # article | tldr | takeaways | transcript
timestamps = false
chapters = true

[cache]
dir = "~/.cache/readtube"
ttl_days = 30
```

**Precedence:** CLI flags > env vars > config file > auto-detect.

## Unix Pipeline Friendly

- **stdout** = content (article text)
- **stderr** = progress (fetching, generating, etc.)
- **Exit codes**: 0 success, 1 general, 2 bad args, 3 video not found, 4 no transcript, 5 LLM error, 6 output format error

```bash
readtube URL | head -20                     # first 20 lines
readtube URL > article.md 2>/dev/null       # suppress progress
readtube URL --mode transcript | grep -i "neural"  # search transcript
```

## Cache

Transcripts are cached locally to avoid re-fetching:

```bash
readtube cache stats    # show cache size
readtube cache clear    # wipe cache
```

## PDF Support

PDF generation requires system libraries:

```bash
# macOS
brew install pango cairo glib

# Ubuntu/Debian
sudo apt install libpango-1.0-0 libcairo2 libglib2.0-0

# Then install with PDF support
pip install "readtube[pdf] @ git+https://github.com/unbalancedparentheses/readtube.git"
```

## Development

```bash
git clone https://github.com/unbalancedparentheses/readtube.git
cd readtube
pip install -e ".[all]"
pytest
```

320 tests. 20 source files. 2 core dependencies.

## License

MIT
