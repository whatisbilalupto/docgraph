"""Cross-platform mock DITA-OT CLI helper for Phase 18 tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time


def _parse_args(argv: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {"input": "", "format": "", "output": ""}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg.startswith("--input="):
            parsed["input"] = arg.split("=", 1)[1]
        elif arg in ("--input", "-i") and i + 1 < len(argv):
            parsed["input"] = argv[i + 1]
            i += 1
        elif arg.startswith("--format="):
            parsed["format"] = arg.split("=", 1)[1]
        elif arg in ("--format", "-f") and i + 1 < len(argv):
            parsed["format"] = argv[i + 1]
            i += 1
        elif arg.startswith("--output="):
            parsed["output"] = arg.split("=", 1)[1]
        elif arg in ("--output", "-o") and i + 1 < len(argv):
            parsed["output"] = argv[i + 1]
            i += 1
        elif arg.startswith("-i") and len(arg) > 2:
            parsed["input"] = arg[2:]
        elif arg.startswith("-f") and len(arg) > 2:
            parsed["format"] = arg[2:]
        elif arg.startswith("-o") and len(arg) > 2:
            parsed["output"] = arg[2:]
        i += 1
    return parsed


def _append_log_entry(lp: Path, entry: dict[str, object]) -> None:
    """Append a JSON line to lp atomically across concurrent OS processes."""
    lp.parent.mkdir(parents=True, exist_ok=True)
    lock_path = lp.with_name(lp.name + ".lock")
    deadline = time.monotonic() + 10.0
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for lock file '{lock_path}'")
            time.sleep(0.005)
    try:
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    finally:
        try:
            os.unlink(lock_path)
        except FileNotFoundError:
            pass


def main() -> int:
    argv = sys.argv[1:]
    parsed = _parse_args(argv)
    mode = os.environ.get("MOCK_DITA_MODE", "success").strip().lower()

    log_path = os.environ.get("MOCK_DITA_LOG", "").strip()
    if log_path:
        entry: dict[str, object] = {
            "argv": argv,
            "input": parsed["input"],
            "format": parsed["format"],
            "output": parsed["output"],
            "mode": mode,
        }
        _append_log_entry(Path(log_path), entry)

    sleep_raw = os.environ.get("MOCK_DITA_SLEEP_SECONDS", "").strip()
    if mode == "sleep" or sleep_raw:
        delay = float(sleep_raw or "2.5")
        print(f"[INFO] Simulating slow DITA-OT build ({delay}s)...", flush=True)
        time.sleep(delay)

    input_label = parsed["input"] or "unknown.ditamap"
    fmt_label = parsed["format"] or "html5"
    print(f"[INFO] [DOTJ001I]: Processing {input_label} with transtype={fmt_label}", flush=True)

    if mode == "warning":
        print(
            "[WARN] [DOTX031W]: The file missing-guide.dita is not available to resolve link information.",
            flush=True,
        )
        print(
            "[WARN] [DOTX043W]: Key 'missing-api-key' is not defined in the map key definitions (missing key).",
            flush=True,
        )
        print(
            "[WARN] [DOTX066W]: Broken link detected from prereqs.dita to missing-guide.dita.",
            flush=True,
        )

    if mode in ("fail", "failed", "error"):
        print(
            "[WARN] [DOTX031W]: The file missing-guide.dita is not available to resolve link information.",
            flush=True,
        )
        print(
            "[ERROR] [DOTX010E]: Unable to find target for conref=\"missing-target.dita#missing/step-1\".",
            file=sys.stderr,
            flush=True,
        )
        print(
            "[ERROR] [DOTJ012F]: Build failed for input map.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    if parsed["output"]:
        out_dir = Path(parsed["output"])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.html").write_text(
            f"<html><body><h1>Mock Output for {input_label}</h1></body></html>\n",
            encoding="utf-8",
        )

    print("[INFO] Build succeeded.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
