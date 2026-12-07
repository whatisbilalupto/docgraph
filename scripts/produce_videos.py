"""Synthesize Kokoro TTS voiceovers, sync 4K UI clips, and export 3840x2160 60fps H.264 MP4s (no subtitles)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import time

from kokoro_onnx import Kokoro
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models" / "kokoro"
RAW_CLIPS_DIR = ROOT / "media" / "raw_clips"
VIDEOS_OUT_DIR = ROOT / "docs-site" / "docs" / "assets" / "videos"

OUT_WIDTH = 3840
OUT_HEIGHT = 2160


def _run(cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr or proc.stdout}"
        )
    return proc


def _probe_duration(media_path: Path) -> float:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ]
    )
    return max(0.2, float(proc.stdout.strip()))


def _generate_ambient_music(duration_sec: float, out_wav: Path, sample_rate: int = 24000) -> None:
    """Synthesize a gentle, low-level, lyric-free ambient pad at 24kHz."""
    n_samples = int(round(duration_sec * sample_rate))
    t = np.linspace(0.0, duration_sec, n_samples, endpoint=False, dtype=np.float32)
    lfo = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.08 * t)
    pad = (
        0.40 * np.sin(2.0 * np.pi * 130.81 * t)
        + 0.28 * np.sin(2.0 * np.pi * 196.00 * t)
        + 0.18 * np.sin(2.0 * np.pi * 246.94 * t)
        + 0.14 * np.sin(2.0 * np.pi * 329.63 * t)
    ) * lfo
    fade_len = min(int(sample_rate * 1.5), n_samples // 4)
    if fade_len > 0:
        env = np.ones(n_samples, dtype=np.float32)
        env[:fade_len] = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
        env[-fade_len:] = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
        pad *= env
    pad = np.clip(pad * 0.055, -0.9, 0.9)
    sf.write(str(out_wav), pad, sample_rate)


def _synth_voiceover(
    kokoro: Kokoro,
    text: str,
    voice: str,
    raw_wav: Path,
    norm_wav: Path,
) -> float:
    samples, sr = kokoro.create(text, voice=voice, speed=1.0, lang="en-us")
    pad = np.zeros(int(sr * 0.25), dtype=np.float32)
    audio = np.concatenate([samples.astype(np.float32), pad])
    sf.write(str(raw_wav), audio, sr)
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_wav),
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar",
            "48000",
            "-ac",
            "1",
            str(norm_wav),
        ]
    )
    return _probe_duration(norm_wav)


def _card_to_clip(png_path: Path, out_mp4: Path, duration: float = 2.0) -> None:
    _run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(png_path),
            "-vf",
            f"scale={OUT_WIDTH}:{OUT_HEIGHT},fps=60,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "14",
            str(out_mp4),
        ]
    )


def _sync_segment_clip(
    raw_webm: Path,
    out_mp4: Path,
    target_duration: float,
    *,
    zoom: bool = False,
) -> float:
    raw_dur = _probe_duration(raw_webm)
    pts_factor = target_duration / raw_dur
    vf_parts = [f"setpts={pts_factor:.6f}*PTS"]
    if zoom:
        vf_parts.append(
            f"scale=4000:2250,crop={OUT_WIDTH}:{OUT_HEIGHT}:(iw-{OUT_WIDTH})/2:(ih-{OUT_HEIGHT})/2"
        )
    else:
        vf_parts.append(f"scale={OUT_WIDTH}:{OUT_HEIGHT}")
    vf_parts.extend(["fps=60", "format=yuv420p"])

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_webm),
            "-an",
            "-vf",
            ",".join(vf_parts),
            "-t",
            f"{target_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "14",
            str(out_mp4),
        ]
    )
    return _probe_duration(out_mp4)


def produce_video(video_id: str, kokoro: Kokoro) -> Path:
    """Produce final 3840x2160 60fps H.264 MP4 with Kokoro voiceover, ducked music, and xfade (no subtitles)."""
    clip_dir = RAW_CLIPS_DIR / video_id
    manifest = json.loads((clip_dir / "manifest.json").read_text(encoding="utf-8"))
    voice = manifest.get("voice", "af_heart")

    work_dir = clip_dir / "build"
    work_dir.mkdir(parents=True, exist_ok=True)
    VIDEOS_OUT_DIR.mkdir(parents=True, exist_ok=True)

    xfade_dur = 0.35
    title_dur = 2.0
    outro_dur = 2.5

    title_mp4 = work_dir / "00_title.mp4"
    outro_mp4 = work_dir / "99_outro.mp4"
    _card_to_clip(Path(manifest["title_card"]), title_mp4, duration=title_dur)
    _card_to_clip(Path(manifest["outro_card"]), outro_mp4, duration=outro_dur)

    part_mp4s: list[Path] = [title_mp4]
    part_durs: list[float] = [title_dur]
    audio_parts: list[tuple[float, Path]] = []

    timeline_cursor = title_dur - xfade_dur

    for idx, seg in enumerate(manifest["segments"]):
        narration = seg["narration"].strip()
        raw_wav = work_dir / f"voice_{idx:02d}_raw.wav"
        norm_wav = work_dir / f"voice_{idx:02d}_norm.wav"
        seg_dur = _synth_voiceover(kokoro, narration, voice, raw_wav, norm_wav)
        vid_dur = seg_dur + xfade_dur + 0.15

        seg_mp4 = work_dir / f"seg_{idx:02d}_synced.mp4"
        actual_vid_dur = _sync_segment_clip(
            Path(seg["clip"]),
            seg_mp4,
            vid_dur,
            zoom=(idx % 2 == 1),
        )
        part_mp4s.append(seg_mp4)
        part_durs.append(actual_vid_dur)

        audio_start = timeline_cursor + 0.15
        audio_parts.append((audio_start, norm_wav))
        timeline_cursor += actual_vid_dur - xfade_dur

    part_mp4s.append(outro_mp4)
    part_durs.append(outro_dur)
    total_dur = timeline_cursor + outro_dur

    # Prepare voice mix track
    music_wav = work_dir / f"{video_id}_music.wav"
    _generate_ambient_music(total_dur + 0.5, music_wav)

    voice_track_wav = work_dir / f"{video_id}_voice_mix.wav"
    v_cmd = ["ffmpeg", "-y", "-f", "lavfi", "-t", f"{total_dur:.3f}", "-i", "anullsrc=r=48000:cl=mono"]
    for _, apath in audio_parts:
        v_cmd.extend(["-i", str(apath)])

    mix_filters: list[str] = []
    mix_inputs = ["[0:a]"]
    for idx, (start_s, _) in enumerate(audio_parts, start=1):
        ms = int(round(start_s * 1000))
        mix_filters.append(f"[{idx}:a]adelay={ms}|{ms}[a{idx}]")
        mix_inputs.append(f"[a{idx}]")
    mix_filters.append(
        f"{''.join(mix_inputs)}amix=inputs={len(audio_parts) + 1}:normalize=0:duration=first[vtrack]"
    )
    v_cmd.extend(["-filter_complex", ";".join(mix_filters), "-map", "[vtrack]", str(voice_track_wav)])
    _run(v_cmd)

    # Single final 4K composite encode: video xfade + sidechain-ducked background music (-18dB)
    final_mp4 = VIDEOS_OUT_DIR / f"{video_id}.mp4"
    comp_cmd = ["ffmpeg", "-y"]
    for p in part_mp4s:
        comp_cmd.extend(["-i", str(p)])
    voice_idx = len(part_mp4s)
    music_idx = len(part_mp4s) + 1
    comp_cmd.extend(["-i", str(voice_track_wav), "-i", str(music_wav)])

    filter_chains: list[str] = []
    prev_label = "[0:v]"
    offset = part_durs[0] - xfade_dur
    for i in range(1, len(part_mp4s)):
        out_label = f"[v{i}]" if i < len(part_mp4s) - 1 else "[vout]"
        filter_chains.append(
            f"{prev_label}[{i}:v]xfade=transition=fade:duration={xfade_dur:.3f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label
        offset += part_durs[i] - xfade_dur

    filter_chains.append(
        f"[{voice_idx}:a]asplit=2[vmain][vsc];"
        f"[{music_idx}:a][vsc]sidechaincompress=threshold=0.015:ratio=12:attack=25:release=350,"
        f"volume=-18dB[mduck];"
        f"[vmain][mduck]amix=inputs=2:normalize=0:duration=first,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
    )

    comp_cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_chains),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-r",
            "60",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(final_mp4),
        ]
    )
    _run(comp_cmd)
    return final_mp4


def main() -> None:
    parser = argparse.ArgumentParser(description="Produce 4K (3840x2160) 60fps H.264 DocGraph videos with Kokoro TTS.")
    parser.add_argument("video_ids", nargs="+", help="Video script IDs")
    args = parser.parse_args()

    onnx_path = MODELS_DIR / "kokoro-v1.0.onnx"
    voices_path = MODELS_DIR / "voices-v1.0.bin"
    if not onnx_path.is_file() or not voices_path.is_file():
        raise FileNotFoundError(f"Kokoro model files missing under {MODELS_DIR}")

    kokoro = Kokoro(str(onnx_path), str(voices_path))
    for vid in args.video_ids:
        t0 = time.monotonic()
        out = produce_video(vid, kokoro)
        dur = _probe_duration(out)
        print(f"Produced 4K {out} ({dur:.1f}s) in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
