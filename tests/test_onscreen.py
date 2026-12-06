"""On-screen text (OCR of frames) and the --frames modes for Instagram."""

import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from readtube import instagram, onscreen, pipeline
from readtube.errors import SpeechToTextError
from readtube.instagram import AUDIO_FORMAT, VIDEO_FORMAT, InstagramMedia


def solid(grey):
    return Image.new("RGB", (72, 128), (grey, grey, grey))


class TestPickSceneFrames:
    def test_groups_similar_frames_and_keeps_scene_start(self):
        frames = [(0.0, solid(10)), (1.0, solid(12)), (2.0, solid(11)),
                  (3.0, solid(200)), (4.0, solid(201))]
        picked = onscreen.pick_scene_frames(frames)
        assert [t for t, _ in picked] == [0.0, 3.0]
        # middle frame of each scene: 1.0 (grey 12) and 4.0 (grey 201)
        assert picked[0][1].getpixel((0, 0))[0] == 12
        assert picked[1][1].getpixel((0, 0))[0] == 201

    def test_slow_drift_compares_to_scene_start_not_previous_frame(self):
        # each step (4) is below the threshold (6): frame-to-frame would give
        # one scene; against the scene start it splits at 18 and 26.
        frames = [(float(i), solid(10 + 4 * i)) for i in range(5)]
        assert [t for t, _ in onscreen.pick_scene_frames(frames)] == [0.0, 2.0, 4.0]

    def test_caps_number_of_scenes(self):
        frames = [(float(i), solid(0 if i % 2 else 255)) for i in range(200)]
        picked = onscreen.pick_scene_frames(frames, max_scenes=10)
        assert len(picked) == 10
        assert picked[0][0] == 0.0 and picked[-1][0] < 200

    def test_empty(self):
        assert onscreen.pick_scene_frames([]) == []


class TestCleanSceneLines:
    def test_drops_lines_carried_over_from_previous_scene(self):
        out = onscreen.clean_scene_lines([
            (0.0, ["Paso rápido+", "Físico"]),
            (2.0, ["Paso rápido+", "Acelera aún más"]),
        ])
        assert out == [(0.0, ["Paso rápido+", "Físico"]), (2.0, ["Acelera aún más"])]

    def test_repeat_after_a_gap_is_kept(self):
        out = onscreen.clean_scene_lines([(0, ["Físico"]), (1, ["otra"]), (2, ["Físico"])])
        assert [lines for _, lines in out] == [["Físico"], ["otra"], ["Físico"]]

    def test_watermark_on_most_scenes_is_dropped(self):
        scenes = [(float(i), ["@elcorner", f"texto {i}"]) for i in range(6)]
        out = onscreen.clean_scene_lines(scenes)
        assert all("@elcorner" not in lines for _, lines in out)
        assert len(out) == 6

    def test_watermark_compare_ignores_spacing_and_case(self):
        scenes = [(0, ["EL CORNER", "a1x"]), (1, ["ELCORNER", "b2y"]),
                  (2, ["el corner", "c3z"]), (3, ["El Corner", "d4w"])]
        out = onscreen.clean_scene_lines(scenes)
        assert all(len(lines) == 1 for _, lines in out)

    def test_few_scenes_never_judged_as_watermark(self):
        out = onscreen.clean_scene_lines([(0, ["Título"]), (5, ["Título", "Fin"])])
        # second "Título" is a carry-over, but the first one must survive
        assert out == [(0, ["Título"]), (5, ["Fin"])]

    def test_scene_left_empty_is_skipped(self):
        out = onscreen.clean_scene_lines([(0, ["hola"]), (1, ["hola"])])
        assert out == [(0, ["hola"])]


class FakeEngine:
    def __init__(self, by_grey):
        self.by_grey = by_grey
        self.calls = 0

    def __call__(self, img):
        self.calls += 1
        txts, scores = self.by_grey.get(img.getpixel((0, 0))[0], ((), ()))
        return SimpleNamespace(txts=txts, scores=scores)


class TestOcrLines:
    def test_filters_low_confidence_and_letterless_lines(self):
        eng = FakeEngine({5: (("Zapatazo+", "13", "52:33", "EJ+", "dudoso", " Finalización "),
                              (0.99, 0.99, 0.99, 0.99, 0.40, 0.95))})
        assert onscreen.ocr_lines(eng, solid(5)) == ["Zapatazo+", "Finalización"]

    def test_engine_returning_none_fields(self):
        eng = lambda img: SimpleNamespace(txts=None, scores=None)
        assert onscreen.ocr_lines(eng, solid(5)) == []


class TestReadOnscreenText:
    def test_segments_with_prefix_and_durations(self, monkeypatch):
        frames = [(0.0, solid(10)), (1.0, solid(10)), (2.0, solid(200)), (3.0, solid(200))]
        monkeypatch.setattr(onscreen, "sample_frames", lambda p: frames)
        eng = FakeEngine({10: (("Hola", "mundo"), (0.9, 0.9)), 200: (("Chau",), (0.9,))})
        segs = onscreen.read_onscreen_text("v.mp4", "ig_X", verbose=False, engine=eng)
        assert segs == [
            {"text": "[on-screen] Hola / mundo", "start": 0.0, "duration": 2.0},
            {"text": "[on-screen] Chau", "start": 2.0, "duration": 2.0},
        ]
        assert eng.calls == 2  # one OCR per scene, not per frame

    def test_no_text_returns_empty(self, monkeypatch):
        monkeypatch.setattr(onscreen, "sample_frames", lambda p: [(0.0, solid(1))])
        assert onscreen.read_onscreen_text("v.mp4", "x", False, engine=FakeEngine({})) == []

    def test_no_video_track(self, monkeypatch):
        monkeypatch.setattr(onscreen, "sample_frames", lambda p: [])
        with pytest.raises(SpeechToTextError, match="no video track"):
            onscreen.read_onscreen_text("a.m4a", "x", False, engine=FakeEngine({}))

    def test_missing_ocr_dependency_gives_install_hint(self, monkeypatch):
        monkeypatch.setattr(onscreen, "sample_frames", lambda p: [(0.0, solid(1))])
        monkeypatch.setitem(sys.modules, "rapidocr", None)
        with pytest.raises(SpeechToTextError) as e:
            onscreen.read_onscreen_text("v.mp4", "x", False)
        assert "readtube[instagram]" in str(e.value.hint)


SPEECH = [{"text": "hola", "start": 1.0, "duration": 1.0}]
TEXT = [{"text": "[on-screen] cartel", "start": 0.5, "duration": 2.0}]


class TestFramesModes:
    @pytest.fixture
    def env(self, monkeypatch):
        state = {"downloads": [], "speech": list(SPEECH), "text": list(TEXT), "asr_error": None}

        def dl(media, dest, fmt, verbose):
            state["downloads"].append(fmt)
            return dest + ("/a.m4a" if fmt == AUDIO_FORMAT else "/v.mp4")

        def asr(path, vid, verbose=True):
            if state["asr_error"]:
                raise state["asr_error"]
            return state["speech"]

        monkeypatch.setattr(instagram, "download_media", dl)
        monkeypatch.setattr("readtube.asr.transcribe_file", asr)
        monkeypatch.setattr("readtube.onscreen.read_onscreen_text",
                            lambda path, vid, verbose=True: state["text"])
        return state

    def run(self, frames):
        return instagram.get_instagram_segments(InstagramMedia("u", None, {}), "ig_X", False, frames)

    def test_auto_with_speech_never_downloads_video(self, env):
        assert self.run("auto") == (SPEECH, "asr")
        assert env["downloads"] == [AUDIO_FORMAT]

    def test_auto_without_speech_falls_back_to_frames(self, env):
        env["asr_error"] = SpeechToTextError("no speech detected in 'ig_X'")
        assert self.run("auto") == (TEXT, "ocr")
        assert env["downloads"] == [AUDIO_FORMAT, VIDEO_FORMAT]

    def test_auto_does_not_mask_other_asr_errors(self, env):
        env["asr_error"] = SpeechToTextError("speech-to-text support is not installed")
        with pytest.raises(SpeechToTextError, match="not installed"):
            self.run("auto")
        assert env["downloads"] == [AUDIO_FORMAT]

    def test_auto_nothing_at_all(self, env):
        env["asr_error"] = SpeechToTextError("no speech detected in 'ig_X'")
        env["text"] = []
        with pytest.raises(SpeechToTextError, match="no speech or on-screen text"):
            self.run("auto")

    def test_on_merges_by_time(self, env):
        segs, source = self.run("on")
        assert source == "asr+ocr"
        assert [s["text"] for s in segs] == ["[on-screen] cartel", "hola"]

    def test_on_without_speech_still_returns_text(self, env):
        env["asr_error"] = SpeechToTextError("no speech detected in 'ig_X'")
        assert self.run("on") == (TEXT, "asr+ocr")

    def test_off_keeps_the_old_error(self, env):
        env["asr_error"] = SpeechToTextError("no speech detected in 'ig_X'")
        with pytest.raises(SpeechToTextError, match="no speech detected"):
            self.run("off")
        assert env["downloads"] == [AUDIO_FORMAT]

    def test_bad_mode(self, env):
        with pytest.raises(ValueError):
            self.run("always")


class TestDownloadMediaReusesInfo:
    def test_video_format_reselected_locally(self, monkeypatch):
        seen = {}

        class FakeYDL:
            def __init__(self, opts):
                seen["format"] = opts["format"]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def process_ie_result(self, info, download):
                return {"id": "ABC", "ext": "mp4"}

            def prepare_filename(self, info):
                return "/tmp/ABC.mp4"

            def extract_info(self, *a, **k):
                raise AssertionError("must not hit the API again")

        monkeypatch.setattr(instagram.yt_dlp, "YoutubeDL", FakeYDL)
        path = instagram.download_media(InstagramMedia("u", "firefox", {"id": "ABC"}),
                                        "/tmp", VIDEO_FORMAT, False)
        assert path.endswith("ABC.mp4")
        assert seen["format"] == VIDEO_FORMAT


class TestPipelineCacheKeys:
    URL = "https://www.instagram.com/reel/ABC123/"
    INFO = {"title": "T", "video_id": "ig_ABC123", "description": "", "channel": "C",
            "url": URL, "thumbnail": None, "duration": 30, "chapters": []}

    @pytest.fixture
    def setup(self, monkeypatch, tmp_path):
        from readtube.config import Config
        c = Config()
        c.cache.dir = str(tmp_path / "cache")
        calls = []
        media = InstagramMedia(self.URL, None, {"id": "ABC123"})
        monkeypatch.setattr(pipeline, "get_instagram_info", lambda u, b, v: (dict(self.INFO), media))

        def segs(m, vid, verbose, frames="auto"):
            calls.append(frames)
            if frames == "on":
                return TEXT + SPEECH, "asr+ocr"
            return list(TEXT), "ocr"   # a music-only reel

        monkeypatch.setattr(pipeline, "get_instagram_segments", segs)
        return c, calls

    def run(self, config, frames):
        return pipeline.process_single(self.URL, config, mode="transcript",
                                       verbose=False, frames=frames)

    def test_auto_ocr_result_is_cached(self, setup):
        config, calls = setup
        assert self.run(config, "auto") == "[on-screen] cartel"
        assert self.run(config, "auto") == "[on-screen] cartel"
        assert calls == ["auto"]

    def test_off_does_not_reuse_ocr_fallback(self, setup):
        config, calls = setup
        self.run(config, "auto")
        self.run(config, "off")
        assert calls == ["auto", "off"]

    def test_on_has_its_own_entry(self, setup):
        config, calls = setup
        self.run(config, "auto")
        assert self.run(config, "on") == "[on-screen] cartel hola"
        assert calls == ["auto", "on"]


class TestCliFlag:
    def test_frames_passed_through(self, monkeypatch):
        from readtube import cli
        seen = {}

        def fake(url, config, **kw):
            seen.update(kw)
            return ""

        monkeypatch.setattr(pipeline, "process_single", fake)
        cli.main(["https://www.instagram.com/reel/ABC/", "--frames", "on", "-q"])
        assert seen["frames"] == "on"

    def test_default_auto(self, monkeypatch):
        from readtube import cli
        seen = {}
        monkeypatch.setattr(pipeline, "process_single", lambda url, config, **kw: seen.update(kw) or "")
        cli.main(["https://www.instagram.com/reel/ABC/", "-q"])
        assert seen["frames"] == "auto"

    def test_invalid_value_rejected(self):
        from readtube import cli
        with pytest.raises(SystemExit):
            cli.main(["https://www.instagram.com/reel/ABC/", "--frames", "always"])
