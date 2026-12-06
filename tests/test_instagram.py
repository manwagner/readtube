"""Tests for the Instagram source (URL detection, cookie fallback, pipeline wiring)."""

import sys
import types

import pytest

from readtube import instagram, pipeline
from readtube.errors import LoginRequiredError, NetworkError, SpeechToTextError, VideoNotFoundError
from readtube.instagram import (
    _entry_to_video_info,
    _with_cookie_fallback,
    is_instagram_url,
    segments_to_text,
    shortcode,
)

LOGIN_MSG = ("ERROR: [Instagram] X: Requested content is not available, rate-limit reached "
             "or login required. Use --cookies-from-browser or --cookies for the authentication.")


class TestUrlDetection:
    @pytest.mark.parametrize("url,code", [
        ("https://www.instagram.com/reels/De1tiVKMSJc/", "De1tiVKMSJc"),
        ("https://www.instagram.com/reel/De1tiVKMSJc/?igsh=abc123", "De1tiVKMSJc"),
        ("https://instagram.com/p/C_x-Y9z/", "C_x-Y9z"),
        ("http://m.instagram.com/tv/ABC123", "ABC123"),
        ("instagram.com/reel/ABC123", "ABC123"),
        ("https://www.instagram.com/easportsfces/reel/ABC123/", "ABC123"),
        ("  https://www.instagram.com/reel/ABC123/  ", "ABC123"),
        ("HTTPS://WWW.INSTAGRAM.COM/REEL/ABC123/", "ABC123"),
    ])
    def test_matches(self, url, code):
        assert is_instagram_url(url)
        assert shortcode(url) == code

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.instagram.com/easportsfces/",          # profile, not a reel
        "https://www.instagram.com/stories/user/123/",
        "https://notinstagram.com/reel/ABC123/",
        "https://evil.com/?u=https://www.instagram.com/reel/ABC123/",
        "",
    ])
    def test_rejects(self, url):
        assert not is_instagram_url(url)
        assert shortcode(url) is None


class TestEntryMapping:
    def test_uses_caption_when_title_is_generic(self):
        info = _entry_to_video_info({
            "id": "De1tiVKMSJc",
            "title": "Video by easportsfces",
            "description": "Los 11 mejores playstyles por posición de #FC27\nsegunda línea",
            "uploader": "EA SPORTS FC ESPAÑA",
            "duration": 59.03,
        }, "https://www.instagram.com/reels/De1tiVKMSJc/")
        assert info["title"] == "Los 11 mejores playstyles por posición de #FC27"
        assert info["video_id"] == "ig_De1tiVKMSJc"
        assert info["channel"] == "EA SPORTS FC ESPAÑA"
        assert info["url"] == "https://www.instagram.com/reel/De1tiVKMSJc/"
        assert info["duration"] == 59
        assert info["chapters"] == []

    def test_missing_fields_fall_back(self):
        info = _entry_to_video_info({}, "https://www.instagram.com/reel/ABC/")
        assert info["video_id"] == "ig_ABC"
        assert info["title"] == "Instagram reel ABC"
        assert info["channel"] == "Unknown"
        assert info["duration"] == 0

    def test_none_description_and_duration(self):
        info = _entry_to_video_info({"id": "X", "description": None, "duration": None, "title": None},
                                    "https://www.instagram.com/reel/X/")
        assert info["description"] == ""
        assert info["duration"] == 0

    def test_long_caption_truncated(self):
        info = _entry_to_video_info({"id": "X", "description": "a" * 500}, "u")
        assert len(info["title"]) == 120

    def test_id_prefix_avoids_youtube_cache_collision(self):
        # An 11-char shortcode could equal a YouTube video id.
        info = _entry_to_video_info({"id": "dQw4w9WgXcQ"}, "u")
        assert info["video_id"] != "dQw4w9WgXcQ"


class TestCookieFallback:
    def test_anonymous_success_uses_no_cookies(self):
        calls = []
        result, used = _with_cookie_fallback("u", lambda b: calls.append(b) or "ok", None, False)
        assert (result, used, calls) == ("ok", None, [None])

    def test_login_wall_retries_with_firefox(self):
        calls = []

        def action(browser):
            calls.append(browser)
            if browser is None:
                raise Exception(LOGIN_MSG)
            return "ok"

        result, used = _with_cookie_fallback("u", action, None, False)
        assert (result, used, calls) == ("ok", "firefox", [None, "firefox"])

    def test_explicit_browser_is_not_overridden(self):
        calls = []

        def action(browser):
            calls.append(browser)
            raise Exception(LOGIN_MSG)

        with pytest.raises(LoginRequiredError) as e:
            _with_cookie_fallback("u", action, "chrome", False)
        assert calls == ["chrome"]
        assert "chrome" in e.value.hint

    def test_fallback_also_fails(self):
        with pytest.raises(LoginRequiredError) as e:
            _with_cookie_fallback("u", lambda b: (_ for _ in ()).throw(Exception(LOGIN_MSG)), None, False)
        assert "firefox" in e.value.hint

    def test_non_login_error_does_not_retry(self):
        calls = []

        def action(browser):
            calls.append(browser)
            raise Exception("Unsupported URL: whatever")

        with pytest.raises(VideoNotFoundError):
            _with_cookie_fallback("u", action, None, False)
        assert calls == [None]

    def test_network_error_translated(self):
        with pytest.raises(NetworkError):
            _with_cookie_fallback("u", lambda b: (_ for _ in ()).throw(Exception("Connection reset")), None, False)

    def test_cookie_db_error_is_not_a_login_wall(self):
        # A locked Firefox cookie DB mentions "cookie" but is not a login wall.
        with pytest.raises(VideoNotFoundError):
            _with_cookie_fallback(
                "u", lambda b: (_ for _ in ()).throw(Exception("could not copy firefox cookie database")),
                "firefox", False)


class TestSegmentsToText:
    SEGS = [
        {"text": "Hola.", "start": 0.0, "duration": 19.5},
        {"text": "Segundo tramo.", "start": 19.9, "duration": 20.0},
        {"text": "Final.", "start": 3725.0, "duration": 5.0},
    ]

    def test_plain(self):
        assert segments_to_text(self.SEGS) == "Hola. Segundo tramo. Final."

    def test_timestamps(self):
        assert segments_to_text(self.SEGS, include_timestamps=True).splitlines() == [
            "[0:00] Hola.", "[0:19] Segundo tramo.", "[1:02:05] Final.",
        ]

    def test_empty(self):
        assert segments_to_text([]) == ""


class TestAsr:
    def test_missing_dependency_gives_install_hint(self, monkeypatch):
        from readtube import asr
        monkeypatch.setitem(sys.modules, "onnx_asr", None)  # forces ImportError
        with pytest.raises(SpeechToTextError) as e:
            asr.transcribe_file("x.m4a", "ig_X", verbose=False)
        assert "readtube[instagram]" in e.value.hint

    def test_no_speech_raises(self, monkeypatch):
        import numpy as np
        from readtube import asr

        class FakeModel:
            def with_vad(self, vad):
                return self

            def recognize(self, wav, sample_rate):
                return [types.SimpleNamespace(text="  ", start=0.0, end=1.0)]

        fake = types.SimpleNamespace(load_model=lambda name: FakeModel(), load_vad=lambda name: None)
        monkeypatch.setitem(sys.modules, "onnx_asr", fake)
        monkeypatch.setattr(asr, "decode_audio", lambda p: np.ones(16000, dtype=np.float32))
        with pytest.raises(SpeechToTextError, match="no speech"):
            asr.transcribe_file("x.m4a", "ig_X", verbose=False)

    def test_segments_built(self, monkeypatch):
        import numpy as np
        from readtube import asr

        class FakeModel:
            def with_vad(self, vad):
                return self

            def recognize(self, wav, sample_rate):
                return [types.SimpleNamespace(text=" Hola ", start=1.0, end=3.5)]

        fake = types.SimpleNamespace(load_model=lambda name: FakeModel(), load_vad=lambda name: None)
        monkeypatch.setitem(sys.modules, "onnx_asr", fake)
        monkeypatch.setattr(asr, "decode_audio", lambda p: np.ones(16000, dtype=np.float32))
        assert asr.transcribe_file("x.m4a", "ig_X", verbose=False) == [
            {"text": "Hola", "start": 1.0, "duration": 2.5}]

    def test_empty_audio_raises(self, monkeypatch):
        import numpy as np
        from readtube import asr
        monkeypatch.setitem(sys.modules, "onnx_asr", types.SimpleNamespace())
        monkeypatch.setattr(asr, "decode_audio", lambda p: np.zeros(0, dtype=np.float32))
        with pytest.raises(SpeechToTextError, match="no audio"):
            asr.transcribe_file("x.m4a", "ig_X", verbose=False)


class TestPipelineWiring:
    URL = "https://www.instagram.com/reel/ABC123/"
    INFO = {"title": "T", "video_id": "ig_ABC123", "description": "", "channel": "C",
            "url": "https://www.instagram.com/reel/ABC123/", "thumbnail": None,
            "duration": 30, "chapters": []}
    SEGS = [{"text": "Hola mundo.", "start": 65.0, "duration": 3.0}]

    @pytest.fixture
    def config(self, tmp_path):
        from readtube.config import Config
        c = Config()
        c.cache.dir = str(tmp_path / "cache")
        return c

    @pytest.fixture
    def mocks(self, monkeypatch):
        calls = {"segments": [], "youtube": 0}
        media = instagram.InstagramMedia(self.URL, "firefox", {"id": "ABC123"})
        monkeypatch.setattr(pipeline, "get_instagram_info", lambda url, b, v: (dict(self.INFO), media))

        def segs(m, vid, verbose, frames="auto"):
            calls["segments"].append(m.browser)
            return list(self.SEGS), "asr"

        monkeypatch.setattr(pipeline, "get_instagram_segments", segs)

        def yt(*a, **k):
            calls["youtube"] += 1
            raise AssertionError("YouTube path must not run for Instagram URLs")

        monkeypatch.setattr(pipeline, "get_video_info", yt)
        monkeypatch.setattr(pipeline, "get_transcript", yt)
        monkeypatch.setattr(pipeline, "get_transcript_segments", yt)
        return calls

    def test_transcript_mode(self, config, mocks):
        out = pipeline.process_single(self.URL, config, mode="transcript", verbose=False)
        assert out == "Hola mundo."
        assert mocks["segments"] == ["firefox"]  # handle from the info step is reused
        assert mocks["youtube"] == 0

    def test_cache_shared_between_plain_and_timestamps(self, config, mocks):
        pipeline.process_single(self.URL, config, mode="transcript", verbose=False)
        out = pipeline.process_single(self.URL, config, mode="transcript", timestamps=True, verbose=False)
        assert out == "[1:05] Hola mundo."
        assert len(mocks["segments"]) == 1  # second run served from cache

    def test_article_mode_skips_sponsorblock_and_youtube_links(self, config, mocks, monkeypatch):
        class FakeBackend:
            def generate(self, prompt, system):
                assert "Hola mundo." in prompt
                return "Artículo [1:05] fin."

        monkeypatch.setattr(pipeline, "get_backend", lambda *a, **k: FakeBackend())
        monkeypatch.setattr(pipeline, "resolve_llm_config", lambda *a: ("ollama", "m", None))
        monkeypatch.setattr(pipeline, "remove_sponsors",
                            lambda *a: (_ for _ in ()).throw(AssertionError("no sponsorblock")))
        monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
        out = pipeline.process_single(self.URL, config, mode="article", timestamps=True, verbose=False)
        assert "youtube.com" not in out
        assert "[1:05]" in out

    def test_youtube_url_does_not_touch_instagram(self, config, monkeypatch):
        monkeypatch.setattr(pipeline, "get_instagram_info",
                            lambda *a: (_ for _ in ()).throw(AssertionError("ig path")))
        monkeypatch.setattr(pipeline, "get_video_info", lambda url: {
            "title": "Y", "video_id": "dQw4w9WgXcQ", "channel": "C", "url": url, "chapters": []})
        monkeypatch.setattr(pipeline, "get_transcript", lambda *a, **k: "texto")
        out = pipeline.process_single("https://www.youtube.com/watch?v=dQw4w9WgXcQ", config,
                                      mode="transcript", verbose=False)
        assert out == "texto"


class TestCli:
    def test_flag_passed_through(self, monkeypatch):
        from readtube import cli
        seen = {}

        def fake(**kwargs):
            seen.update(kwargs)
            return ""

        monkeypatch.setattr(pipeline, "process_single", fake)
        cli.main(["https://www.instagram.com/reel/ABC/", "--mode", "transcript",
                  "--cookies-from-browser", "chrome"])
        assert seen["cookies_browser"] == "chrome"
        assert seen["url"] == "https://www.instagram.com/reel/ABC/"
