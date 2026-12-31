# Auto-Clip & Subtitle Indonesia

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![FFmpeg](https://img.shields.io/badge/ffmpeg-required-orange)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**[Bahasa Indonesia](#bahasa-indonesia) · [English](#english)**

## Bahasa Indonesia

**Auto-Clip & Subtitle Indonesia** mengubah video horizontal panjang (podcast, webinar, wawancara, YouTube) menjadi klip vertikal **9:16 (1080×1920)** siap unggah untuk Reels, TikTok, dan YouTube Shorts, lengkap dengan **subtitle bahasa Indonesia** yang dibakar ke video.

Hanya butuh **Python 3.10+** dan **FFmpeg**. Tidak ada dependensi Python pihak ketiga.

### Fitur

- Membaca cue sheet `cues.json` (`id`, `title`, `start`, `end`, `crop_mode`, `subtitle_style`).
- 4 mode crop: `center`, `left`, `right`, dan `blur_bg` (video utuh di tengah dengan latar belakang buram).
- Memotong dan menggeser waktu subtitle `.srt` untuk setiap klip (relatif terhadap awal klip, dipotong sesuai durasi klip).
- Mengubah subtitle menjadi `.ass` bergaya dengan margin *safe zone* TikTok/Reels: `bold_yellow`, `clean_white`, `boxed_dark`.
- Membakar subtitle ke MP4 vertikal 1080×1920 (H.264 + AAC, `faststart`).
- `find-segments`: menganalisis transkrip SRT, menilai kepadatan kata hook/kata kunci, dan menyarankan segmen highlight dengan durasi target (misalnya 30–60 detik) sebagai `cues.json` siap edit.
- `--dry-run`: menampilkan perintah FFmpeg dan membuat SRT/ASS per klip tanpa encode.
- Menu interaktif bahasa Indonesia (`launcher.py`, `start-windows.bat`, `start-mac-linux.sh`).

### Instalasi

1. Instal Python 3.10 atau lebih baru: <https://www.python.org/downloads/> (centang *Add Python to PATH* di Windows).
2. Instal FFmpeg:
   - Windows: `winget install Gyan.FFmpeg`
   - macOS: `brew install ffmpeg`
   - Ubuntu/Debian: `sudo apt install ffmpeg`
3. Ekstrak paket, lalu cek instalasi: `python autoclip.py check`

### Penggunaan cepat

```bash
# 1. (Opsional) Cari segmen highlight dari transkrip
python autoclip.py find-segments --srt samples/transcript_id.srt --out cues.json --min-duration 30 --max-duration 60 --top 5

# 2. Uji coba tanpa render
python autoclip.py render --video video_saya.mp4 --cues samples/cues_sample.json --srt samples/transcript_id.srt --out output --dry-run

# 3. Render semua klip
python autoclip.py render --video video_saya.mp4 --cues samples/cues_sample.json --srt samples/transcript_id.srt --out output

# Hanya klip tertentu
python autoclip.py render --video video_saya.mp4 --cues cues.json --srt transkrip.srt --only clip01 clip03
```

Atau klik dua kali `start-windows.bat` (Windows) / jalankan `bash start-mac-linux.sh` (macOS/Linux).

Transkrip SRT bisa dibuat dari YouTube (subtitle otomatis → unduh), Whisper, atau editor subtitle. Simpan sebagai UTF-8.

### Format cues.json

```json
{
  "clips": [
    {
      "id": "clip01",
      "title": "Kenapa konten pendek menang",
      "start": "00:00:02,000",
      "end": "00:00:14,500",
      "crop_mode": "center",
      "subtitle_style": "bold_yellow"
    }
  ]
}
```

| Field | Keterangan |
|---|---|
| `start`, `end` | Detik (angka) atau `HH:MM:SS,mmm` / `MM:SS` |
| `crop_mode` | `center`, `left`, `right`, `blur_bg` (default `center`) |
| `subtitle_style` | `bold_yellow`, `clean_white`, `boxed_dark` (default `bold_yellow`) |

### Kustomisasi

- Gaya subtitle (font, ukuran, warna, margin) ada di `ASS_STYLES` dan `SAFE_MARGIN_*` dalam `autoclip.py`. Warna ASS berformat `&HAABBGGRR`.
- Daftar kata hook ada di `HOOK_WORDS` / `HOOK_PHRASES`; tambahkan kata kunci topik lewat `--keyword`.
- Kualitas video lewat `--crf` (default 20).

### Pengujian

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## English

**Auto-Clip & Subtitle Indonesia** turns long horizontal videos (podcasts, webinars, interviews, YouTube) into ready-to-post **9:16 (1080×1920)** vertical clips for Reels, TikTok, and YouTube Shorts, with styled **Indonesian subtitles** burned in.

Requires only **Python 3.10+** and **FFmpeg**; no third-party Python dependencies.

- Reads a `cues.json` cue sheet (`id`, `title`, `start`, `end`, `crop_mode`: `center` | `left` | `right` | `blur_bg`, optional `subtitle_style`: `bold_yellow` | `clean_white` | `boxed_dark`).
- Slices and time-shifts an Indonesian `.srt` per clip (relative to clip start, clamped to clip duration) and converts it to styled `.ass` with TikTok/Reels safe-zone margins.
- Burns subtitles into 1080×1920 vertical MP4 via FFmpeg.
- `find-segments` scores transcript segments by hook/keyword density within a target duration and exports an editable `cues.json`.
- `--dry-run` prints the exact FFmpeg commands and writes per-clip SRT/ASS files without encoding.
- Interactive menu for non-technical users.

```bash
python autoclip.py check
python autoclip.py find-segments --srt samples/transcript_id.srt --out cues.json --min-duration 30 --max-duration 60
python autoclip.py render --video input.mp4 --cues samples/cues_sample.json --srt samples/transcript_id.srt --out output --dry-run
python autoclip.py render --video input.mp4 --cues samples/cues_sample.json --srt samples/transcript_id.srt --out output
pip install -r requirements-dev.txt && python -m pytest -q
```

## License

MIT — see [LICENSE.txt](LICENSE.txt).
