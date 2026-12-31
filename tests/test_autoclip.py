"""Tes untuk shortform-autoclip-id. Jalankan: python -m pytest -q"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import autoclip as ac  # noqa: E402

SAMPLES = ROOT / "samples"
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe tidak terpasang")

SRT = """1
00:00:01,000 --> 00:00:04,000
Halo semuanya.

2
00:00:04,500 --> 00:00:08,000
Kenapa konten pendek
lebih disukai?

3
00:00:12,000 --> 00:00:15,250
<i>Ternyata</i> ini rahasianya.
"""


# ----------------------------- waktu -----------------------------
def test_parse_time_formats():
    assert ac.parse_time(12.5) == 12.5
    assert ac.parse_time("12.5") == 12.5
    assert ac.parse_time("00:01:02,500") == 62.5
    assert ac.parse_time("00:01:02.250") == 62.25
    assert ac.parse_time("01:02:03") == 3723
    assert ac.parse_time("02:03,5") == 123.5


def test_parse_time_invalid():
    for bad in ("abc", "-3", "00:99:00", None):
        with pytest.raises(ac.AutoClipError):
            ac.parse_time(bad)


def test_format_times():
    assert ac.format_srt_time(62.5) == "00:01:02,500"
    assert ac.format_srt_time(3661.007) == "01:01:01,007"
    assert ac.format_ass_time(62.5) == "0:01:02.50"
    assert ac.format_srt_time(-1) == "00:00:00,000"


# ----------------------------- SRT -----------------------------
def test_parse_srt_basic():
    subs = ac.parse_srt(SRT)
    assert len(subs) == 3
    assert subs[0].start == 1.0 and subs[0].end == 4.0
    assert subs[1].text == "Kenapa konten pendek\nlebih disukai?"
    assert subs[2].text == "Ternyata ini rahasianya."  # tag HTML dibuang


def test_parse_srt_bom_crlf_and_missing_index():
    content = "\ufeff00:00:00,000 --> 00:00:02,000\r\nSatu\r\n\r\n7\r\n00:00:03.000 --> 00:00:04.000\r\nDua\r\n"
    subs = ac.parse_srt(content)
    assert [s.text for s in subs] == ["Satu", "Dua"]
    assert subs[1].start == 3.0


def test_write_srt_roundtrip():
    subs = ac.parse_srt(SRT)
    again = ac.parse_srt(ac.write_srt(subs))
    assert [(s.start, s.end, s.text) for s in again] == [(s.start, s.end, s.text) for s in subs]


def test_load_sample_srt():
    subs = ac.load_srt(SAMPLES / "transcript_id.srt")
    assert len(subs) >= 10
    assert subs[-1].end > 50


def test_load_srt_missing(tmp_path):
    with pytest.raises(ac.AutoClipError):
        ac.load_srt(tmp_path / "tidak-ada.srt")


# ----------------------------- slice / shift -----------------------------
def test_slice_shifts_relative_to_clip_start():
    subs = ac.parse_srt(SRT)
    out = ac.slice_subtitles(subs, 4.0, 10.0)
    assert len(out) == 1
    assert out[0].start == pytest.approx(0.5)
    assert out[0].end == pytest.approx(4.0)


def test_slice_clamps_to_clip_boundaries():
    subs = ac.parse_srt(SRT)
    # klip 2.0 -> 6.0: subtitle pertama mulai sebelum klip, kedua berakhir setelah klip
    out = ac.slice_subtitles(subs, 2.0, 6.0)
    assert out[0].start == 0.0
    assert out[0].end == pytest.approx(2.0)
    assert out[1].start == pytest.approx(2.5)
    assert out[1].end == pytest.approx(4.0)  # clamp ke durasi klip


def test_slice_drops_non_overlapping_and_renumbers():
    subs = ac.parse_srt(SRT)
    out = ac.slice_subtitles(subs, 11.0, 20.0)
    assert len(out) == 1 and out[0].index == 1
    assert out[0].start == pytest.approx(1.0)
    assert ac.slice_subtitles(subs, 8.5, 11.5) == []


def test_slice_invalid_duration():
    with pytest.raises(ac.AutoClipError):
        ac.slice_subtitles(ac.parse_srt(SRT), 5.0, 5.0)


# ----------------------------- ASS -----------------------------
def test_build_ass_header_and_safe_zone():
    ass = ac.build_ass(ac.parse_srt(SRT), "bold_yellow")
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    style_line = next(l for l in ass.splitlines() if l.startswith("Style: Default"))
    fields = style_line.split(",")
    assert fields[18] == "2"  # Alignment bawah-tengah
    assert int(fields[21]) >= 400  # MarginV aman dari UI bawah TikTok/Reels
    assert int(fields[20]) >= 120  # MarginR aman dari tombol sisi kanan
    assert "&H0000FFFF" in style_line  # kuning


@pytest.mark.parametrize("style", ac.SUBTITLE_STYLES)
def test_build_ass_all_styles(style):
    ass = ac.build_ass(ac.parse_srt(SRT), style)
    assert ass.count("Dialogue:") == 3
    assert "Dialogue: 0,0:00:01.00,0:00:04.00,Default" in ass
    assert "Kenapa konten pendek lebih\\Ndisukai?" in ass


def test_boxed_style_uses_box_border():
    ass = ac.build_ass([], "boxed_dark")
    fields = next(l for l in ass.splitlines() if l.startswith("Style: Default")).split(",")
    assert fields[15] == "3"


def test_build_ass_unknown_style():
    with pytest.raises(ac.AutoClipError):
        ac.build_ass([], "neon")


def test_ass_escape_and_wrap():
    assert ac.ass_escape("a {b} c") == "a \\{b\\} c"
    wrapped = ac.wrap_text("Ini adalah kalimat subtitle yang cukup panjang untuk dibungkus menjadi beberapa baris")
    assert "\n" in wrapped
    assert all(len(line) <= 60 for line in wrapped.split("\n"))


# ----------------------------- cues -----------------------------
def test_load_sample_cues():
    clips = ac.load_cues(SAMPLES / "cues_sample.json")
    assert len(clips) == 4
    assert clips[0].start == 2.0 and clips[0].end == 14.5
    assert {c.crop_mode for c in clips} == set(ac.CROP_MODES)


def test_validate_cues_accepts_list():
    clips = ac.validate_cues([{"id": "a", "start": 0, "end": 5}])
    assert clips[0].crop_mode == "center" and clips[0].subtitle_style == "bold_yellow"


@pytest.mark.parametrize("bad", [
    {"clips": []},
    {"clips": [{"id": "x", "start": 10, "end": 5}]},
    {"clips": [{"id": "x", "start": 0, "end": 5, "crop_mode": "zoom"}]},
    {"clips": [{"id": "x", "start": 0, "end": 5, "subtitle_style": "pink"}]},
    {"clips": [{"id": "x", "end": 5}]},
    {"clips": [{"id": "x", "start": 0, "end": 5}, {"id": "x", "start": 6, "end": 9}]},
    {"nope": []},
    "string",
])
def test_validate_cues_rejects_invalid(bad):
    with pytest.raises(ac.AutoClipError):
        ac.validate_cues(bad)


def test_load_cues_bad_json(tmp_path):
    p = tmp_path / "cues.json"
    p.write_text("{rusak", encoding="utf-8")
    with pytest.raises(ac.AutoClipError):
        ac.load_cues(p)


# ----------------------------- filter & command -----------------------------
def test_video_filter_crop_modes():
    c, cx = ac.video_filter("center", None)
    assert not cx and "1080:1920" in c and "(iw-ow)/2" in c
    assert "x='0'" in ac.video_filter("left", None)[0]
    assert "iw-ow" in ac.video_filter("right", None)[0]
    b, cx = ac.video_filter("blur_bg", None)
    assert cx and "boxblur" in b and "[vout]" in b


def test_escape_filter_path_windows_drive():
    esc = ac.escape_filter_path(r"C:\Users\Budi\out\clip 1.ass")
    assert esc.startswith("C\\:/Users/Budi/")


def test_build_command_contains_seek_and_subtitle(tmp_path):
    clip = ac.Clip("c1", "Judul", 3.0, 9.5, "center", "bold_yellow")
    cmd = ac.build_ffmpeg_command(clip, "in.mp4", tmp_path / "o.mp4", tmp_path / "o.ass")
    assert cmd[cmd.index("-ss") + 1] == "3.000"
    assert cmd[cmd.index("-t") + 1] == "6.500"
    vf = cmd[cmd.index("-vf") + 1]
    assert "ass='" in vf
    assert "libx264" in cmd and "+faststart" in cmd


# ----------------------------- dry-run -----------------------------
def test_dry_run_writes_subtitles_without_video(tmp_path):
    out = tmp_path / "dry"
    results = ac.render_clips("tidak-perlu-ada.mp4", SAMPLES / "cues_sample.json",
                              SAMPLES / "transcript_id.srt", out, dry_run=True, log=lambda *_: None)
    assert len(results) == 4
    for r in results:
        assert r.srt.exists() and r.ass.exists()
        assert not r.output.exists()
        assert not r.rendered
    first = ac.parse_srt(results[0].srt.read_text(encoding="utf-8"))
    assert first[0].start == pytest.approx(0.0)  # 0.5 - 2.0 di-clamp ke 0
    assert all(s.end <= results[0].clip.duration + 1e-6 for s in first)


def test_dry_run_cli_prints_commands(tmp_path, capsys):
    rc = ac.main(["render", "--video", "x.mp4", "--cues", str(SAMPLES / "cues_sample.json"),
                  "--srt", str(SAMPLES / "transcript_id.srt"), "--out", str(tmp_path), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.count("ffmpeg") >= 4
    assert "DRY-RUN" in out
    assert not list(tmp_path.glob("*.mp4"))


def test_render_only_filter(tmp_path):
    results = ac.render_clips("x.mp4", SAMPLES / "cues_sample.json", None, tmp_path,
                              dry_run=True, only=["clip02"], log=lambda *_: None)
    assert [r.clip.id for r in results] == ["clip02"]
    assert results[0].ass is None
    with pytest.raises(ac.AutoClipError):
        ac.render_clips("x.mp4", SAMPLES / "cues_sample.json", None, tmp_path,
                        dry_run=True, only=["zzz"], log=lambda *_: None)


def test_cli_invalid_cues_returns_error(tmp_path, capsys):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"clips": [{"id": "a", "start": 5, "end": 1}]}), encoding="utf-8")
    rc = ac.main(["render", "--video", "x.mp4", "--cues", str(p), "--dry-run"])
    assert rc == 2
    assert "tidak valid" in capsys.readouterr().err


# ----------------------------- find-segments -----------------------------
def test_score_text_hooks():
    high, hits = ac.score_text("Kenapa rahasia ini ternyata penting?")
    low, _ = ac.score_text("Lalu kami berjalan ke kantor.")
    assert high > low
    assert "kenapa" in hits and "?" in hits


def test_find_segments_duration_and_no_overlap():
    subs = ac.load_srt(SAMPLES / "transcript_id.srt")
    segs = ac.find_segments(subs, 15, 30, top=3)
    assert segs
    for s in segs:
        assert 15 <= s.duration <= 30
    for a, b in zip(segs, segs[1:]):
        assert a.end <= b.start


def test_find_segments_prefers_hook_dense_area():
    subs = ac.parse_srt(
        "1\n00:00:00,000 --> 00:00:05,000\nHari ini cuaca cerah dan kami duduk santai.\n\n"
        "2\n00:00:05,000 --> 00:00:10,000\nKami minum teh bersama di teras rumah.\n\n"
        "3\n00:00:10,000 --> 00:00:15,000\nLalu kami melihat taman yang hijau.\n\n"
        "4\n00:00:20,000 --> 00:00:25,000\nKenapa banyak pemula gagal? Ini rahasianya.\n\n"
        "5\n00:00:25,000 --> 00:00:30,000\nKesalahan terbesar adalah tidak tahu tips ini.\n\n"
        "6\n00:00:30,000 --> 00:00:35,000\nJangan sampai kamu melewatkan trik penting ini!\n\n"
    )
    segs = ac.find_segments(subs, 10, 15, top=1)
    assert len(segs) == 1
    assert segs[0].start >= 20.0


def test_find_segments_invalid_range():
    with pytest.raises(ac.AutoClipError):
        ac.find_segments(ac.parse_srt(SRT), 60, 30)


def test_find_segments_cli_exports_cues(tmp_path):
    out = tmp_path / "cues.json"
    rc = ac.main(["find-segments", "--srt", str(SAMPLES / "transcript_id.srt"), "--out", str(out),
                  "--min-duration", "12", "--max-duration", "25", "--top", "3", "--keyword", "subtitle"])
    assert rc == 0
    clips = ac.load_cues(out)  # hasil bisa langsung dipakai untuk render
    assert 1 <= len(clips) <= 3


# ----------------------------- end-to-end FFmpeg -----------------------------
@pytest.fixture(scope="module")
def synthetic_video(tmp_path_factory):
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg tidak terpasang")
    path = tmp_path_factory.mktemp("video") / "sumber_horizontal.mp4"
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
        "-t", "60", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ], check=True)
    return path


@needs_ffmpeg
def test_check_command():
    assert ac.main(["check"]) == 0


@needs_ffmpeg
def test_e2e_render_vertical_with_burned_subtitles(synthetic_video, tmp_path):
    out = tmp_path / "render"
    results = ac.render_clips(synthetic_video, SAMPLES / "cues_sample.json",
                              SAMPLES / "transcript_id.srt", out, log=lambda *_: None)
    assert len(results) == 4
    for r in results:
        assert r.rendered and r.output.exists() and r.output.stat().st_size > 1000
        info = ac.probe_video(r.output)
        assert (info["width"], info["height"]) == (1080, 1920), r.clip.id
        assert info["has_audio"]
        assert abs(info["duration"] - r.clip.duration) < 0.35, (r.clip.id, info["duration"])
        assert r.subtitle_count > 0


@needs_ffmpeg
def test_e2e_subtitles_actually_burned(synthetic_video, tmp_path):
    """Bandingkan frame dengan dan tanpa subtitle: piksel di area subtitle harus berbeda."""
    cues = tmp_path / "c.json"
    cues.write_text(json.dumps([{"id": "s", "title": "sub", "start": 3, "end": 8}]), encoding="utf-8")
    with_sub = ac.render_clips(synthetic_video, cues, SAMPLES / "transcript_id.srt", tmp_path / "a",
                               log=lambda *_: None)[0].output
    no_sub = ac.render_clips(synthetic_video, cues, None, tmp_path / "b", log=lambda *_: None)[0].output

    def frame(p):
        res = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2", "-i", str(p), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True)
        return res.stdout

    fa, fb = frame(with_sub), frame(no_sub)
    assert len(fa) == len(fb) == 1080 * 1920
    # area subtitle: sekitar y = 1250..1440 (di atas MarginV 480 dari bawah)
    diff = sum(1 for y in range(1200, 1460) for x in range(80, 1000, 2)
               if abs(fa[y * 1080 + x] - fb[y * 1080 + x]) > 40)
    assert diff > 200, diff


@needs_ffmpeg
def test_e2e_portrait_source_and_missing_audio(tmp_path):
    src = tmp_path / "portrait.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=25",
                    "-t", "4", "-pix_fmt", "yuv420p", str(src)], check=True)
    cues = tmp_path / "c.json"
    cues.write_text(json.dumps([{"id": "p", "start": 0, "end": 3, "crop_mode": "blur_bg"}]), encoding="utf-8")
    r = ac.render_clips(src, cues, None, tmp_path / "o", log=lambda *_: None)[0]
    info = ac.probe_video(r.output)
    assert (info["width"], info["height"]) == (1080, 1920)
