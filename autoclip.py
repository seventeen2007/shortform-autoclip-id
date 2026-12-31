#!/usr/bin/env python3
"""shortform-autoclip-id — ubah video horizontal panjang menjadi klip vertikal 9:16
dengan subtitle bahasa Indonesia bergaya TikTok/Reels/Shorts.

Hanya memakai pustaka standar Python 3.10+ dan FFmpeg/ffprobe.

Contoh:
  python autoclip.py render --video podcast.mp4 --cues samples/cues_sample.json \
      --srt samples/transcript_id.srt --out output
  python autoclip.py render --video podcast.mp4 --cues cues.json --srt t.srt --dry-run
  python autoclip.py find-segments --srt samples/transcript_id.srt --out cues.json \
      --min-duration 30 --max-duration 60 --top 5
  python autoclip.py check
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

__version__ = "1.0.0"

OUT_W, OUT_H = 1080, 1920
CROP_MODES = ("center", "left", "right", "blur_bg")
SUBTITLE_STYLES = ("bold_yellow", "clean_white", "boxed_dark")
DEFAULT_CROP = "center"
DEFAULT_STYLE = "bold_yellow"


class AutoClipError(Exception):
    """Kesalahan yang bisa ditampilkan ke pengguna dengan pesan yang jelas."""


# --------------------------------------------------------------------------- #
# Waktu
# --------------------------------------------------------------------------- #
_TS_RE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$")


def parse_time(value) -> float:
    """Ubah angka detik, 'MM:SS', 'HH:MM:SS', 'HH:MM:SS,mmm' atau 'HH:MM:SS.mmm' ke detik."""
    if isinstance(value, bool):
        raise AutoClipError(f"Waktu tidak valid: {value!r}")
    if isinstance(value, (int, float)):
        if value < 0:
            raise AutoClipError(f"Waktu tidak boleh negatif: {value!r}")
        return float(value)
    if not isinstance(value, str):
        raise AutoClipError(f"Waktu tidak valid: {value!r}")
    text = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    m = _TS_RE.match(text)
    if not m:
        raise AutoClipError(f"Format waktu tidak dikenali: {value!r}")
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2))
    seconds = int(m.group(3))
    frac = m.group(4) or "0"
    millis = int(frac.ljust(3, "0"))
    if m.group(1) is not None and minutes > 59:
        raise AutoClipError(f"Menit tidak valid: {value!r}")
    if seconds > 59:
        raise AutoClipError(f"Detik tidak valid: {value!r}")
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def format_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_ass_time(seconds: float) -> str:
    cs = int(round(max(0.0, seconds) * 100))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def format_seconds(seconds: float) -> str:
    return f"{seconds:.3f}"


# --------------------------------------------------------------------------- #
# SRT
# --------------------------------------------------------------------------- #
@dataclass
class Subtitle:
    start: float
    end: float
    text: str
    index: int = 0


_ARROW_RE = re.compile(
    r"(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)"
)
_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}")


def read_text_file(path: Path | str) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            if enc == "utf-16" and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_srt(content: str) -> list[Subtitle]:
    """Parse isi file SRT (toleran terhadap BOM, CRLF, nomor urut hilang, tag HTML)."""
    content = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", content.strip())
    subs: list[Subtitle] = []
    for block in blocks:
        lines = [ln for ln in block.split("\n")]
        arrow_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if arrow_idx is None:
            continue
        m = _ARROW_RE.search(lines[arrow_idx])
        if not m:
            continue
        start = parse_time(m.group(1))
        end = parse_time(m.group(2))
        text_lines = [ln.strip() for ln in lines[arrow_idx + 1:]]
        text = "\n".join(ln for ln in text_lines if ln)
        text = _TAG_RE.sub("", text).strip()
        if not text or end <= start:
            continue
        subs.append(Subtitle(start=start, end=end, text=text, index=len(subs) + 1))
    subs.sort(key=lambda s: (s.start, s.end))
    for i, s in enumerate(subs, 1):
        s.index = i
    return subs


def load_srt(path: Path | str) -> list[Subtitle]:
    p = Path(path)
    if not p.is_file():
        raise AutoClipError(f"File subtitle tidak ditemukan: {p}")
    subs = parse_srt(read_text_file(p))
    if not subs:
        raise AutoClipError(f"Tidak ada subtitle yang bisa dibaca dari: {p}")
    return subs


def write_srt(subs: Sequence[Subtitle]) -> str:
    parts = []
    for i, s in enumerate(subs, 1):
        parts.append(f"{i}\n{format_srt_time(s.start)} --> {format_srt_time(s.end)}\n{s.text}\n")
    return "\n".join(parts)


def slice_subtitles(
    subs: Sequence[Subtitle],
    clip_start: float,
    clip_end: float,
    min_visible: float = 0.05,
) -> list[Subtitle]:
    """Ambil subtitle yang beririsan dengan [clip_start, clip_end], geser waktunya
    relatif terhadap awal klip, dan potong (clamp) ke durasi klip."""
    duration = clip_end - clip_start
    if duration <= 0:
        raise AutoClipError("Durasi klip harus lebih dari 0")
    out: list[Subtitle] = []
    for s in subs:
        if s.end <= clip_start or s.start >= clip_end:
            continue
        new_start = max(0.0, s.start - clip_start)
        new_end = min(duration, s.end - clip_start)
        if new_end - new_start < min_visible:
            continue
        out.append(Subtitle(round(new_start, 3), round(new_end, 3), s.text, len(out) + 1))
    return out


# --------------------------------------------------------------------------- #
# ASS
# --------------------------------------------------------------------------- #
# Warna ASS: &HAABBGGRR
ASS_STYLES: dict[str, dict] = {
    # Kuning tebal dengan garis tepi hitam tebal — gaya khas TikTok.
    "bold_yellow": dict(
        font="Arial", size=76, bold=-1, primary="&H0000FFFF", secondary="&H000000FF",
        outline_colour="&H00000000", back="&H80000000", border_style=1, outline=6,
        shadow=2,
    ),
    # Putih bersih, tepi tipis.
    "clean_white": dict(
        font="Arial", size=68, bold=-1, primary="&H00FFFFFF", secondary="&H000000FF",
        outline_colour="&H00000000", back="&H80000000", border_style=1, outline=4,
        shadow=1,
    ),
    # Putih di atas kotak gelap semi-transparan.
    "boxed_dark": dict(
        font="Arial", size=66, bold=-1, primary="&H00FFFFFF", secondary="&H000000FF",
        outline_colour="&H96000000", back="&H96000000", border_style=3, outline=14,
        shadow=0,
    ),
}

# Safe zone 9:16: bagian bawah (±20%) tertutup caption/nama akun, sisi kanan
# tertutup tombol like/komentar/share, bagian atas tertutup judul aplikasi.
SAFE_MARGIN_V = 480
SAFE_MARGIN_L = 80
SAFE_MARGIN_R = 150


def ass_escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    return "\\N".join(lines)


def wrap_text(text: str, max_chars: int = 26, max_lines: int = 3) -> str:
    """Bungkus teks panjang agar tidak melebihi lebar layar vertikal."""
    words = text.replace("\n", " ").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) <= max_chars or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        # gabungkan kelebihan baris ke baris terakhir (jarang terjadi)
        lines = lines[: max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return "\n".join(lines)


def build_ass(
    subs: Sequence[Subtitle],
    style: str = DEFAULT_STYLE,
    title: str = "",
    wrap: bool = True,
) -> str:
    if style not in ASS_STYLES:
        raise AutoClipError(f"Gaya subtitle tidak dikenal: {style!r}. Pilihan: {', '.join(SUBTITLE_STYLES)}")
    st = ASS_STYLES[style]
    header = [
        "[Script Info]",
        f"; Dibuat oleh shortform-autoclip-id {__version__}",
        f"Title: {title or 'AutoClip ID'}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {OUT_W}",
        f"PlayResY: {OUT_H}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        (
            f"Style: Default,{st['font']},{st['size']},{st['primary']},{st['secondary']},"
            f"{st['outline_colour']},{st['back']},{st['bold']},0,0,0,100,100,0,0,"
            f"{st['border_style']},{st['outline']},{st['shadow']},2,"
            f"{SAFE_MARGIN_L},{SAFE_MARGIN_R},{SAFE_MARGIN_V},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for s in subs:
        text = wrap_text(s.text) if wrap else s.text
        events.append(
            f"Dialogue: 0,{format_ass_time(s.start)},{format_ass_time(s.end)},Default,,0,0,0,,{ass_escape(text)}"
        )
    return "\n".join(header + events) + "\n"


# --------------------------------------------------------------------------- #
# Cue sheet
# --------------------------------------------------------------------------- #
@dataclass
class Clip:
    id: str
    title: str
    start: float
    end: float
    crop_mode: str = DEFAULT_CROP
    subtitle_style: str = DEFAULT_STYLE
    extra: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def slug(self) -> str:
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{self.id}-{self.title}").strip("-")
        return base[:80] or str(self.id)


def load_cues(path: Path | str) -> list[Clip]:
    p = Path(path)
    if not p.is_file():
        raise AutoClipError(f"File cue tidak ditemukan: {p}")
    try:
        data = json.loads(read_text_file(p))
    except json.JSONDecodeError as e:
        raise AutoClipError(f"cues.json bukan JSON yang valid: {e}") from e
    return validate_cues(data)


def validate_cues(data) -> list[Clip]:
    if isinstance(data, dict):
        items = data.get("clips")
        if items is None:
            raise AutoClipError("cues.json harus berupa daftar klip atau objek dengan kunci 'clips'")
    elif isinstance(data, list):
        items = data
    else:
        raise AutoClipError("cues.json harus berupa daftar klip atau objek dengan kunci 'clips'")
    if not isinstance(items, list) or not items:
        raise AutoClipError("Daftar klip kosong")
    clips: list[Clip] = []
    seen: set[str] = set()
    errors: list[str] = []
    for i, item in enumerate(items, 1):
        label = f"Klip #{i}"
        if not isinstance(item, dict):
            errors.append(f"{label}: harus berupa objek JSON")
            continue
        cid = str(item.get("id", f"clip{i:02d}")).strip()
        label = f"Klip '{cid}'"
        title = str(item.get("title", cid)).strip() or cid
        try:
            if "start" not in item or "end" not in item:
                raise AutoClipError("wajib memiliki 'start' dan 'end'")
            start = parse_time(item["start"])
            end = parse_time(item["end"])
        except AutoClipError as e:
            errors.append(f"{label}: {e}")
            continue
        if end <= start:
            errors.append(f"{label}: 'end' ({item['end']}) harus lebih besar dari 'start' ({item['start']})")
            continue
        crop = str(item.get("crop_mode", DEFAULT_CROP) or DEFAULT_CROP).strip().lower()
        if crop not in CROP_MODES:
            errors.append(f"{label}: crop_mode '{crop}' tidak dikenal (pilihan: {', '.join(CROP_MODES)})")
            continue
        style = str(item.get("subtitle_style", DEFAULT_STYLE) or DEFAULT_STYLE).strip().lower()
        if style not in SUBTITLE_STYLES:
            errors.append(f"{label}: subtitle_style '{style}' tidak dikenal (pilihan: {', '.join(SUBTITLE_STYLES)})")
            continue
        if cid in seen:
            errors.append(f"{label}: id duplikat")
            continue
        seen.add(cid)
        extra = {k: v for k, v in item.items() if k not in {"id", "title", "start", "end", "crop_mode", "subtitle_style"}}
        clips.append(Clip(cid, title, start, end, crop, style, extra))
    if errors:
        raise AutoClipError("Cue sheet tidak valid:\n- " + "\n- ".join(errors))
    return clips


# --------------------------------------------------------------------------- #
# FFmpeg
# --------------------------------------------------------------------------- #
def find_binary(name: str) -> str | None:
    env = os.environ.get(name.upper())
    if env and Path(env).exists():
        return env
    return shutil.which(name)


def escape_filter_path(path: Path | str) -> str:
    """Escape path untuk dipakai di dalam nilai opsi filter FFmpeg (mis. ass=...)."""
    s = str(path).replace("\\", "/")
    s = s.replace(":", "\\:")
    s = s.replace("'", "'\\\\\\''")
    for ch in "[]{},;":
        s = s.replace(ch, "\\" + ch)
    return s


def video_filter(crop_mode: str, ass_path: Path | str | None) -> tuple[str, bool]:
    """Kembalikan (filter, is_complex). Output selalu 1080x1920."""
    sub = f",ass='{escape_filter_path(ass_path)}'" if ass_path else ""
    if crop_mode == "blur_bg":
        chain = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUT_W}:{OUT_H},boxblur=luma_radius=30:luma_power=2[bgb];"
            f"[fg]scale={OUT_W}:-2:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1{sub}[vout]"
        )
        return chain, True
    if crop_mode not in CROP_MODES:
        raise AutoClipError(f"crop_mode tidak dikenal: {crop_mode}")
    # Potong area 9:16 terbesar dari sumber, lalu skala ke 1080x1920.
    w = "min(iw\\,ih*9/16)"
    h = "min(ih\\,iw*16/9)"
    if crop_mode == "center":
        x = "(iw-ow)/2"
    elif crop_mode == "left":
        x = "0"
    else:
        x = "iw-ow"
    y = "(ih-oh)/2"
    chain = f"crop=w='{w}':h='{h}':x='{x}':y='{y}',scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1{sub}"
    return chain, False


def build_ffmpeg_command(
    clip: Clip,
    video: Path | str,
    output: Path | str,
    ass_path: Path | str | None = None,
    ffmpeg: str = "ffmpeg",
    crf: int = 20,
    preset: str = "veryfast",
) -> list[str]:
    flt, complex_ = video_filter(clip.crop_mode, ass_path)
    cmd = [
        ffmpeg, "-hide_banner", "-y",
        "-ss", format_seconds(clip.start),
        "-t", format_seconds(clip.duration),
        "-i", str(video),
    ]
    if complex_:
        cmd += ["-filter_complex", flt, "-map", "[vout]", "-map", "0:a?"]
    else:
        cmd += ["-vf", flt, "-map", "0:v:0", "-map", "0:a?"]
    cmd += [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-movflags", "+faststart",
        str(output),
    ]
    return cmd


def quote_command(cmd: Sequence[str]) -> str:
    import shlex
    if os.name == "nt":
        return subprocess.list2cmdline(list(cmd))
    return shlex.join(cmd)


def probe_video(path: Path | str, ffprobe: str | None = None) -> dict:
    ffprobe = ffprobe or find_binary("ffprobe")
    if not ffprobe:
        raise AutoClipError("ffprobe tidak ditemukan. Instal FFmpeg terlebih dahulu.")
    res = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise AutoClipError(f"ffprobe gagal membaca {path}: {res.stderr.strip()}")
    data = json.loads(res.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    dur = data.get("format", {}).get("duration") or (v or {}).get("duration") or 0
    return {
        "width": int(v["width"]) if v else 0,
        "height": int(v["height"]) if v else 0,
        "duration": float(dur or 0),
        "has_audio": a is not None,
        "video_codec": (v or {}).get("codec_name"),
    }


# --------------------------------------------------------------------------- #
# Render
# --------------------------------------------------------------------------- #
@dataclass
class ClipResult:
    clip: Clip
    output: Path
    srt: Path | None
    ass: Path | None
    command: list[str]
    rendered: bool
    subtitle_count: int


def render_clips(
    video: Path | str,
    cues: Path | str | Sequence[Clip],
    srt: Path | str | None = None,
    out_dir: Path | str = "output",
    dry_run: bool = False,
    only: Iterable[str] | None = None,
    crf: int = 20,
    log=print,
) -> list[ClipResult]:
    clips = list(cues) if not isinstance(cues, (str, Path)) else load_cues(cues)
    if only:
        wanted = {str(x) for x in only}
        missing = wanted - {c.id for c in clips}
        if missing:
            raise AutoClipError(f"ID klip tidak ada di cue sheet: {', '.join(sorted(missing))}")
        clips = [c for c in clips if c.id in wanted]
    video = Path(video)
    ffmpeg = find_binary("ffmpeg")
    if not dry_run:
        if not ffmpeg:
            raise AutoClipError("FFmpeg tidak ditemukan. Instal FFmpeg atau jalankan dengan --dry-run.")
        if not video.is_file():
            raise AutoClipError(f"Video sumber tidak ditemukan: {video}")
        info = probe_video(video)
        for c in clips:
            if info["duration"] and c.start >= info["duration"]:
                raise AutoClipError(
                    f"Klip '{c.id}' mulai di {c.start:.2f}s, melebihi durasi video ({info['duration']:.2f}s)"
                )
    subs = load_srt(srt) if srt else []
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    results: list[ClipResult] = []
    for clip in clips:
        srt_path = ass_path = None
        sliced: list[Subtitle] = []
        if srt:
            sliced = slice_subtitles(subs, clip.start, clip.end)
            srt_path = out / f"{clip.slug}.srt"
            ass_path = out / f"{clip.slug}.ass"
            srt_path.write_text(write_srt(sliced), encoding="utf-8")
            ass_path.write_text(build_ass(sliced, clip.subtitle_style, clip.title), encoding="utf-8")
        output = out / f"{clip.slug}.mp4"
        cmd = build_ffmpeg_command(clip, video, output, ass_path, ffmpeg or "ffmpeg", crf=crf)
        log(f"[{clip.id}] {clip.title} | {format_srt_time(clip.start)} -> {format_srt_time(clip.end)} "
            f"({clip.duration:.1f}s) | crop={clip.crop_mode} | gaya={clip.subtitle_style}"
            + (f" | {len(sliced)} baris subtitle" if srt else ""))
        log("  $ " + quote_command(cmd))
        rendered = False
        if not dry_run:
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                tail = "\n".join(res.stderr.strip().splitlines()[-8:])
                raise AutoClipError(f"FFmpeg gagal untuk klip '{clip.id}':\n{tail}")
            rendered = True
            log(f"  -> selesai: {output}")
        results.append(ClipResult(clip, output, srt_path, ass_path, cmd, rendered, len(sliced)))
    return results


# --------------------------------------------------------------------------- #
# find-segments
# --------------------------------------------------------------------------- #
HOOK_WORDS = {
    # kata pemicu / hook bahasa Indonesia
    "kenapa": 2.0, "mengapa": 2.0, "rahasia": 2.5, "ternyata": 2.0, "tips": 2.0,
    "cara": 1.2, "jangan": 1.8, "penting": 1.5, "kesalahan": 2.2, "salah": 1.5,
    "gratis": 1.5, "hasil": 1.0, "masalah": 1.2, "solusi": 1.5, "ingat": 1.2,
    "sebenarnya": 1.5, "bayangkan": 1.8, "tahukah": 2.2, "fakta": 1.8, "trik": 2.0,
    "wajib": 1.5, "hindari": 1.8, "gagal": 1.5, "sukses": 1.5, "pelajaran": 1.5,
    "kunci": 1.3, "mudah": 1.0, "cepat": 1.0, "terbaik": 1.3, "pernah": 1.0,
    "jujur": 1.2, "percaya": 1.0, "uang": 1.2, "bisnis": 1.0, "cuan": 1.8,
    "viral": 1.5, "pemula": 1.5, "modal": 1.2, "strategi": 1.2, "rahasianya": 2.5,
    "intinya": 1.3, "padahal": 1.2, "awas": 1.8, "hati-hati": 1.8, "stop": 1.5,
}
HOOK_PHRASES = {
    "tahukah kamu": 3.0, "tahukah kalian": 3.0, "pernah nggak": 2.5, "pernah gak": 2.5,
    "yang perlu kamu tahu": 2.5, "ini dia": 1.5, "coba bayangkan": 2.5,
    "jangan sampai": 2.5, "kesalahan terbesar": 3.0, "cara paling": 2.5,
}
OPENERS = ("kenapa", "mengapa", "ternyata", "tahukah", "pernah", "bayangkan", "jangan",
           "rahasia", "tips", "cara", "jadi", "oke", "nah", "coba", "kalau", "jujur")


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w-]+", text.lower())


def score_text(text: str, extra_keywords: dict[str, float] | None = None) -> tuple[float, list[str]]:
    low = text.lower()
    hits: list[str] = []
    score = 0.0
    table = dict(HOOK_WORDS)
    if extra_keywords:
        table.update(extra_keywords)
    for tok in _tokens(low):
        if tok in table:
            score += table[tok]
            hits.append(tok)
    for phrase, w in HOOK_PHRASES.items():
        if phrase in low:
            score += w
            hits.append(phrase)
    if "?" in text:
        score += 1.5
        hits.append("?")
    if "!" in text:
        score += 0.5
    if re.search(r"\d", text):
        score += 0.4  # angka/data sering menarik perhatian
    return score, hits


@dataclass
class Segment:
    start: float
    end: float
    score: float
    text: str
    hits: list[str]
    first_index: int
    last_index: int

    @property
    def duration(self) -> float:
        return self.end - self.start


def find_segments(
    subs: Sequence[Subtitle],
    min_duration: float = 30.0,
    max_duration: float = 60.0,
    top: int = 5,
    keywords: Iterable[str] | None = None,
    max_gap: float = 4.0,
) -> list[Segment]:
    """Cari kandidat segmen highlight dengan durasi antara min_duration dan
    max_duration detik, dinilai dari kepadatan kata hook/kata kunci."""
    if min_duration <= 0 or max_duration < min_duration:
        raise AutoClipError("Rentang durasi tidak valid: pastikan 0 < min-duration <= max-duration")
    extra = {k.strip().lower(): 2.0 for k in (keywords or []) if k and k.strip()}
    n = len(subs)
    candidates: list[Segment] = []
    for i in range(n):
        for j in range(i, n):
            start = subs[i].start
            end = subs[j].end
            dur = end - start
            if dur > max_duration:
                break
            if dur < min_duration:
                continue
            # lewati kandidat yang memuat jeda sangat panjang (kemungkinan ganti topik/hening)
            if any(subs[k + 1].start - subs[k].end > max_gap for k in range(i, j)):
                continue
            text = " ".join(s.text.replace("\n", " ") for s in subs[i:j + 1])
            raw, hits = score_text(text, extra)
            words = max(1, len(_tokens(text)))
            density = raw / (words / 20.0)  # skor per ~20 kata
            opener_bonus = 1.5 if _tokens(subs[i].text)[:1] and _tokens(subs[i].text)[0] in OPENERS else 0.0
            ending_bonus = 0.8 if subs[j].text.rstrip().endswith((".", "!", "?")) else 0.0
            target_mid = (min_duration + max_duration) / 2
            length_bonus = 0.5 * (1 - abs(dur - target_mid) / max(1.0, target_mid))
            score = density + opener_bonus + ending_bonus + length_bonus
            candidates.append(Segment(start, end, round(score, 3), text, hits, i, j))
    candidates.sort(key=lambda s: (-s.score, s.start))
    chosen: list[Segment] = []
    for cand in candidates:
        if any(not (cand.end <= c.start or cand.start >= c.end) for c in chosen):
            continue
        chosen.append(cand)
        if len(chosen) >= top:
            break
    chosen.sort(key=lambda s: s.start)
    return chosen


def segments_to_cues(segments: Sequence[Segment], crop_mode: str = DEFAULT_CROP,
                     subtitle_style: str = DEFAULT_STYLE) -> dict:
    clips = []
    for k, s in enumerate(segments, 1):
        words = s.text.split()
        title = " ".join(words[:7]).rstrip(".,!?")
        clips.append({
            "id": f"clip{k:02d}",
            "title": title,
            "start": round(s.start, 3),
            "end": round(s.end, 3),
            "crop_mode": crop_mode,
            "subtitle_style": subtitle_style,
            "score": s.score,
            "hooks": sorted(set(s.hits)),
            "preview": s.text[:220],
        })
    return {
        "_catatan": "Hasil otomatis find-segments. Periksa dan sesuaikan start/end, crop_mode, "
                    "dan subtitle_style sebelum render. Field score/hooks/preview hanya informasi.",
        "clips": clips,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def cmd_check(_args) -> int:
    ffmpeg = find_binary("ffmpeg")
    ffprobe = find_binary("ffprobe")
    print(f"Python   : {sys.version.split()[0]}")
    print(f"ffmpeg   : {ffmpeg or 'TIDAK DITEMUKAN'}")
    print(f"ffprobe  : {ffprobe or 'TIDAK DITEMUKAN'}")
    if ffmpeg:
        res = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True)
        has_ass = any(line.split()[1:2] == ["ass"] for line in res.stdout.splitlines() if line.strip())
        print(f"filter ass (libass): {'tersedia' if has_ass else 'TIDAK tersedia'}")
        return 0 if has_ass else 2
    print("Instal FFmpeg: https://ffmpeg.org/download.html (Windows: winget install Gyan.FFmpeg)")
    return 1


def cmd_render(args) -> int:
    results = render_clips(
        video=args.video, cues=args.cues, srt=args.srt, out_dir=args.out,
        dry_run=args.dry_run, only=args.only, crf=args.crf,
    )
    mode = "DRY-RUN (tidak ada video yang di-encode)" if args.dry_run else "RENDER"
    print(f"\n{mode}: {len(results)} klip diproses. Folder output: {Path(args.out).resolve()}")
    return 0


def cmd_find(args) -> int:
    subs = load_srt(args.srt)
    segs = find_segments(subs, args.min_duration, args.max_duration, args.top, args.keyword)
    if not segs:
        print("Tidak ada segmen yang memenuhi rentang durasi. Coba kecilkan --min-duration "
              "atau pastikan transkrip cukup panjang.")
        return 1
    cues = segments_to_cues(segs, args.crop_mode, args.subtitle_style)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Ditemukan {len(segs)} kandidat segmen:")
    for c in cues["clips"]:
        print(f"  {c['id']}  {format_srt_time(c['start'])} -> {format_srt_time(c['end'])}  "
              f"skor={c['score']}  hook={', '.join(c['hooks']) or '-'}\n      {c['title']}")
    print(f"Cue sheet siap diedit: {out.resolve()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="autoclip",
        description="Auto-clip video horizontal menjadi klip vertikal 9:16 dengan subtitle Indonesia.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sp = p.add_subparsers(dest="command", required=True)

    r = sp.add_parser("render", help="Potong, ubah ke 9:16, dan bakar subtitle sesuai cues.json")
    r.add_argument("--video", "-v", required=True, help="Video sumber (mp4/mov/mkv, biasanya horizontal)")
    r.add_argument("--cues", "-c", required=True, help="Cue sheet JSON berisi daftar klip")
    r.add_argument("--srt", "-s", help="Subtitle/transkrip .srt bahasa Indonesia (opsional)")
    r.add_argument("--out", "-o", default="output", help="Folder output (default: output)")
    r.add_argument("--dry-run", action="store_true",
                   help="Tampilkan perintah FFmpeg dan buat SRT/ASS per klip tanpa encode video")
    r.add_argument("--only", nargs="+", help="Hanya proses klip dengan id tertentu")
    r.add_argument("--crf", type=int, default=20, help="Kualitas x264 (lebih kecil = lebih bagus, default 20)")
    r.set_defaults(func=cmd_render)

    f = sp.add_parser("find-segments", help="Sarankan segmen highlight dari transkrip SRT")
    f.add_argument("--srt", "-s", required=True, help="Transkrip .srt")
    f.add_argument("--out", "-o", default="cues.json", help="Cue sheet output (default: cues.json)")
    f.add_argument("--min-duration", type=float, default=30.0, help="Durasi minimum segmen (detik)")
    f.add_argument("--max-duration", type=float, default=60.0, help="Durasi maksimum segmen (detik)")
    f.add_argument("--top", type=int, default=5, help="Jumlah kandidat maksimum")
    f.add_argument("--keyword", "-k", nargs="*", default=[], help="Kata kunci tambahan sesuai topik")
    f.add_argument("--crop-mode", choices=CROP_MODES, default=DEFAULT_CROP)
    f.add_argument("--subtitle-style", choices=SUBTITLE_STYLES, default=DEFAULT_STYLE)
    f.set_defaults(func=cmd_find)

    c = sp.add_parser("check", help="Cek ketersediaan FFmpeg/ffprobe dan dukungan subtitle")
    c.set_defaults(func=cmd_check)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except AutoClipError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nDibatalkan.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
