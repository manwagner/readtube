"""Session-safety measures for Instagram: Firefox User-Agent, single API hit, batch pacing."""

import sys

import pytest

from readtube import instagram, pipeline
from readtube.instagram import (
    InstagramMedia,
    _ydl_opts,
    download_audio,
    firefox_user_agent,
    parse_browser_spec,
)


class TestParseBrowserSpec:
    @pytest.mark.parametrize("spec,expected", [
        ("firefox", ("firefox", None, None, None)),
        ("Firefox", ("firefox", None, None, None)),
        ("firefox:Secundaria", ("firefox", "Secundaria", None, None)),
        ("chrome+gnomekeyring:Profile 1", ("chrome", "Profile 1", "GNOMEKEYRING", None)),
        ("firefox::Personal", ("firefox", None, None, "Personal")),
        ("firefox:default-release::Work", ("firefox", "default-release", None, "Work")),
        ("firefox:C:/Users/x/Profiles/abc", ("firefox", "C:/Users/x/Profiles/abc", None, None)),
    ])
    def test_parse(self, spec, expected):
        assert parse_browser_spec(spec) == expected


@pytest.fixture
def ff_root(tmp_path, monkeypatch):
    """Fake Firefox Profiles root with two profiles of different versions."""
    import os
    import time

    root = tmp_path / "Profiles"
    old = root / "aaa.default"
    new = root / "bbb.default-release"
    for d, ver in ((old, "154.0.1_2026/2026"), (new, "161.0.1_2026/2026")):
        d.mkdir(parents=True)
        (d / "cookies.sqlite").write_bytes(b"")
        (d / "compatibility.ini").write_text(f"[Compatibility]\nLastVersion={ver}\nLastOSABI=WINNT\n")
    now = time.time()
    os.utime(old / "cookies.sqlite", (now - 1000, now - 1000))
    os.utime(new / "cookies.sqlite", (now, now))
    import yt_dlp.cookies
    monkeypatch.setattr(yt_dlp.cookies, "_firefox_browser_dirs", lambda: iter([str(root)]))
    return root


class TestFirefoxUserAgent:
    def test_picks_most_recently_used_profile(self, ff_root):
        ua = firefox_user_agent()
        assert "rv:161.0) Gecko/20100101 Firefox/161.0" in ua

    def test_named_profile(self, ff_root):
        assert "Firefox/154.0" in firefox_user_agent("aaa.default")

    def test_profile_as_path(self, ff_root):
        assert "Firefox/154.0" in firefox_user_agent(str(ff_root / "aaa.default"))

    def test_platform_token(self, ff_root, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        assert firefox_user_agent().startswith("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:161.0)")
        monkeypatch.setattr(sys, "platform", "win32")
        assert firefox_user_agent().startswith("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:161.0)")

    def test_unknown_profile(self, ff_root):
        assert firefox_user_agent("does-not-exist") is None

    def test_no_firefox_installed(self, tmp_path, monkeypatch):
        import yt_dlp.cookies
        monkeypatch.setattr(yt_dlp.cookies, "_firefox_browser_dirs", lambda: iter([str(tmp_path / "nope")]))
        assert firefox_user_agent() is None

    def test_missing_or_garbled_compatibility_ini(self, ff_root):
        (ff_root / "bbb.default-release" / "compatibility.ini").write_text("garbage")
        assert firefox_user_agent() is None
        (ff_root / "bbb.default-release" / "compatibility.ini").unlink()
        assert firefox_user_agent() is None

    def test_yt_dlp_internal_missing(self, monkeypatch):
        import yt_dlp.cookies
        monkeypatch.delattr(yt_dlp.cookies, "_firefox_browser_dirs")
        assert firefox_user_agent() is None


class TestYdlOpts:
    def test_firefox_sets_matching_ua(self, ff_root):
        opts = _ydl_opts("firefox")
        assert opts["cookiesfrombrowser"] == ("firefox", None, None, None)
        assert "Firefox/161.0" in opts["http_headers"]["User-Agent"]

    def test_firefox_profile_spec(self, ff_root):
        opts = _ydl_opts("firefox:aaa.default")
        assert opts["cookiesfrombrowser"][1] == "aaa.default"
        assert "Firefox/154.0" in opts["http_headers"]["User-Agent"]

    def test_other_browser_keeps_default_ua(self):
        opts = _ydl_opts("chrome")
        assert opts["cookiesfrombrowser"] == ("chrome", None, None, None)
        assert "http_headers" not in opts

    def test_anonymous_has_no_cookies_or_ua(self):
        opts = _ydl_opts(None)
        assert "cookiesfrombrowser" not in opts and "http_headers" not in opts

    def test_firefox_without_version_falls_back_silently(self, monkeypatch):
        monkeypatch.setattr(instagram, "firefox_user_agent", lambda p: None)
        assert "http_headers" not in _ydl_opts("firefox")


class FakeYDL:
    """Records which yt-dlp entry points were used."""
    calls = []
    fail_process = False

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def process_ie_result(self, info, download=True):
        FakeYDL.calls.append(("process", download))
        if FakeYDL.fail_process:
            raise Exception("HTTP Error 403: URL signature expired")
        return info

    def extract_info(self, url, download=True):
        FakeYDL.calls.append(("extract", download))
        return {"id": "ABC"}

    def prepare_filename(self, info):
        return f"/tmp/{info['id']}.m4a"


@pytest.fixture
def fake_ydl(monkeypatch):
    FakeYDL.calls = []
    FakeYDL.fail_process = False
    monkeypatch.setattr(instagram.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


class TestSingleApiHit:
    def test_info_then_download_extracts_once(self, fake_ydl):
        info, media = instagram.get_instagram_info("https://www.instagram.com/reel/ABC/", "chrome", False)
        assert info["video_id"] == "ig_ABC"
        download_audio(media, "/tmp", False)
        assert fake_ydl.calls == [("extract", False), ("process", True)]

    def test_stale_info_falls_back_to_re_extract(self, fake_ydl):
        fake_ydl.fail_process = True
        media = InstagramMedia("https://www.instagram.com/reel/ABC/", "chrome", {"id": "ABC"})
        assert download_audio(media, "/tmp", False).endswith("ABC.m4a")
        assert fake_ydl.calls == [("process", True), ("extract", True)]

    def test_raw_dict_not_mutated(self, fake_ydl):
        raw = {"id": "ABC"}
        download_audio(InstagramMedia("u", None, raw), "/tmp", False)
        assert raw == {"id": "ABC"}

    def test_download_uses_info_step_browser(self, fake_ydl, monkeypatch):
        seen = []
        monkeypatch.setattr(instagram, "_ydl_opts", lambda b, **k: seen.append(b) or {})
        download_audio(InstagramMedia("u", "firefox", {"id": "ABC"}), "/tmp", False)
        assert seen == ["firefox"]


class TestBatchPacing:
    @pytest.fixture
    def setup(self, tmp_path, monkeypatch):
        from readtube.config import Config
        config = Config()
        config.cache.dir = str(tmp_path / "cache")
        state = {"sleeps": [], "info": [], "single": [], "clock": 1000.0}
        monkeypatch.setattr(pipeline.time, "monotonic", lambda: state["clock"])
        monkeypatch.setattr(pipeline.time, "sleep", lambda s: state["sleeps"].append(s))
        monkeypatch.setattr(pipeline.random, "uniform", lambda a, b: 30.0)

        def get_info(url, browser=None, verbose=True):
            state["info"].append(url)
            return ({"title": url[-4:], "channel": "C", "video_id": url[-4:]}, None)

        monkeypatch.setattr(pipeline, "_get_info", get_info)

        def single(url, config, output_path=None, prefetched=None, **kw):
            state["single"].append((url, prefetched is not None))
            return "ok"

        monkeypatch.setattr(pipeline, "process_single", single)

        def run(urls):
            f = tmp_path / "urls.txt"
            f.write_text("\n".join(urls))
            return pipeline.process_batch(str(f), config, output_dir=str(tmp_path), verbose=False)

        return state, run

    IG1 = "https://www.instagram.com/reel/AAA1/"
    IG2 = "https://www.instagram.com/reel/BBB2/"
    YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_pause_between_consecutive_reels(self, setup):
        state, run = setup
        run([self.IG1, self.IG2, self.IG1])
        assert state["sleeps"] == [30.0, 30.0]  # none before the first

    def test_no_pause_for_youtube_only(self, setup):
        state, run = setup
        run([self.YT, self.YT, self.YT])
        assert state["sleeps"] == []

    def test_single_reel_never_pauses(self, setup):
        state, run = setup
        run([self.YT, self.IG1, self.YT])
        assert state["sleeps"] == []

    def test_time_already_elapsed_is_discounted(self, setup, monkeypatch):
        state, run = setup
        ticks = iter([1000.0, 1025.0, 1025.0])  # 25 s spent between the two reels
        monkeypatch.setattr(pipeline.time, "monotonic", lambda: next(ticks))
        run([self.IG1, self.IG2])
        assert state["sleeps"] == [pytest.approx(5.0)]

    def test_no_sleep_when_gap_already_exceeded(self, setup, monkeypatch):
        state, run = setup
        ticks = iter([1000.0, 1100.0, 1100.0])
        monkeypatch.setattr(pipeline.time, "monotonic", lambda: next(ticks))
        run([self.IG1, self.IG2])
        assert state["sleeps"] == []

    def test_info_fetched_once_per_url(self, setup):
        state, run = setup
        run([self.IG1, self.YT])
        assert state["info"] == [self.IG1, self.YT]
        assert all(prefetched for _, prefetched in state["single"])

    def test_pause_range_is_sane(self):
        lo, hi = pipeline.INSTAGRAM_PAUSE_RANGE
        assert 10 <= lo < hi <= 120
