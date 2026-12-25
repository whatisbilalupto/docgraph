"""Synthesize neural voiceover (edge-tts) + subtitles and mux Playwright WebMs into H.264 MP4s."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


DEFAULT_VOICE = os.environ.get("DOCGRAPH_TTS_VOICE", "en-US-AriaNeural")


def _probe_duration(media_path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def _format_vtt_ts(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{millis:03d}"


async def _synthesize_tts(text: str, out_mp3: Path, voice: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice=voice, rate="+0%")
    await communicate.save(str(out_mp3))


def _mux_scene(webm: Path, mp3: Path, out_mp4: Path, out_vtt: Path, narration: str) -> float:
    vid_dur = _probe_duration(webm)
    aud_dur = _probe_duration(mp3)
    target_dur = max(vid_dur, aud_dur + 0.4)
    pad_dur = max(0.0, target_dur - vid_dur)

    vf = "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p"
    if pad_dur > 0.05:
        vf += f",tpad=stop_mode=clone:stop_duration={pad_dur:.2f}"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(webm),
            "-i",
            str(mp3),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "23",
            "-r",
            "30",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-t",
            f"{target_dur:.2f}",
            str(out_mp4),
        ],
        check=True,
    )

    out_vtt.write_text(
        f"WEBVTT\n\n00:00:00.000 --> {_format_vtt_ts(aud_dur)}\n{narration.strip()}\n",
        encoding="utf-8",
    )
    return target_dur


def _concat_tour(scene_mp4s: list[Path], out_tour: Path, list_file: Path) -> None:
    lines = [f"file '{p.resolve().as_posix()}'" for p in scene_mp4s]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out_tour),
        ],
        check=True,
    )


def main() -> int:
    media_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "media/v4").resolve()
    scenes_path = media_dir / "scenes.json"
    if not scenes_path.is_file():
        print(f"Missing {scenes_path}", file=sys.stderr)
        return 1

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        print("ffmpeg/ffprobe must be installed on PATH", file=sys.stderr)
        return 1

    data = json.loads(scenes_path.read_text(encoding="utf-8"))
    out_videos = media_dir / "videos"
    out_audio = media_dir / "audio"
    out_videos.mkdir(parents=True, exist_ok=True)
    out_audio.mkdir(parents=True, exist_ok=True)

    rendered: list[dict[str, object]] = []
    mp4_list: list[Path] = []
    elapsed = 0.0

    for scene in data["scenes"]:
        sid = scene["id"]
        mp3 = out_audio / f"{sid}.mp3"
        mp4 = out_videos / f"{sid}.mp4"
        vtt = out_videos / f"{sid}.vtt"
        print(f"Synthesizing voiceover ({DEFAULT_VOICE}): {sid}")
        asyncio.run(_synthesize_tts(scene["narration"], mp3, DEFAULT_VOICE))
        dur = _mux_scene(Path(scene["webm"]), mp3, mp4, vtt, scene["narration"])
        rendered.append(
            {
                "id": sid,
                "title": scene["title"],
                "video": f"{sid}.mp4",
                "captions": f"{sid}.vtt",
                "poster": f"{sid}.png",
                "start_sec": round(elapsed, 2),
                "duration_sec": round(dur, 2),
            }
        )
        elapsed += dur
        mp4_list.append(mp4)

    tour_mp4 = out_videos / "docgraph-v4-product-tour.mp4"
    _concat_tour(mp4_list, tour_mp4, media_dir / "concat.txt")

    manifest = {
        "voice": DEFAULT_VOICE,
        "tour_video": tour_mp4.name,
        "total_duration_sec": round(elapsed, 2),
        "chapters": rendered,
    }
    (media_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Rendered {len(rendered)} voiced clips + {tour_mp4.name} ({elapsed:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
