#!/usr/bin/env python3
"""Menu interaktif Auto-Clip & Subtitle ID untuk kreator yang tidak terbiasa dengan terminal."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import autoclip  # noqa: E402


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{prompt}{suffix}: ").strip().strip('"').strip("'")
    except EOFError:
        return default
    return value or default


def pause() -> None:
    try:
        input("\nTekan Enter untuk kembali ke menu...")
    except EOFError:
        pass


def menu_find() -> None:
    srt = ask("Lokasi file transkrip .srt", str(HERE / "samples" / "transcript_id.srt"))
    out = ask("Simpan cue sheet ke", str(HERE / "output" / "cues.json"))
    mn = ask("Durasi minimum klip (detik)", "30")
    mx = ask("Durasi maksimum klip (detik)", "60")
    top = ask("Jumlah kandidat", "5")
    kw = ask("Kata kunci tambahan (pisahkan dengan spasi, boleh kosong)")
    argv = ["find-segments", "--srt", srt, "--out", out, "--min-duration", mn,
            "--max-duration", mx, "--top", top]
    if kw:
        argv += ["--keyword", *kw.split()]
    autoclip.main(argv)


def menu_render(dry: bool) -> None:
    video = ask("Lokasi video sumber (horizontal)", str(HERE / "samples" / "video_contoh.mp4"))
    cues = ask("Lokasi cue sheet", str(HERE / "samples" / "cues_sample.json"))
    srt = ask("Lokasi subtitle .srt (kosongkan dengan '-' jika tanpa subtitle)",
              str(HERE / "samples" / "transcript_id.srt"))
    out = ask("Folder output", str(HERE / "output"))
    argv = ["render", "--video", video, "--cues", cues, "--out", out]
    if srt and srt != "-":
        argv += ["--srt", srt]
    if dry:
        argv.append("--dry-run")
    autoclip.main(argv)


def main() -> int:
    print("=" * 60)
    print("   AUTO-CLIP & SUBTITLE INDONESIA  (Python + FFmpeg)")
    print("   Video panjang horizontal -> klip vertikal 9:16 + subtitle")
    print("=" * 60)
    while True:
        print("\nMenu:")
        print("  1. Cek instalasi FFmpeg")
        print("  2. Cari segmen highlight dari transkrip SRT (buat cues.json)")
        print("  3. Uji coba / dry-run (buat subtitle per klip tanpa render)")
        print("  4. Render klip vertikal 9:16 + subtitle")
        print("  5. Keluar")
        choice = ask("Pilih menu", "1")
        try:
            if choice == "1":
                autoclip.main(["check"])
            elif choice == "2":
                menu_find()
            elif choice == "3":
                menu_render(dry=True)
            elif choice == "4":
                menu_render(dry=False)
            elif choice in ("5", "0", "q", "keluar"):
                print("Sampai jumpa!")
                return 0
            else:
                print("Pilihan tidak dikenal.")
                continue
        except autoclip.AutoClipError as e:
            print(f"ERROR: {e}")
        except Exception as e:  # tampilkan pesan ramah, jangan traceback panjang
            print(f"Terjadi kesalahan: {e}")
        pause()


if __name__ == "__main__":
    sys.exit(main())
