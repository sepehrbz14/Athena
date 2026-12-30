"""Replay accepted feed capture or run a 24-hour public Binance shadow session."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from crypto_bot.intelligence.live_feed_shadow import replay_accepted_capture, run_live_shadow


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("replay", "live"))
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--source-capture-root", type=Path)
    parser.add_argument("--source-summary", type=Path)
    parser.add_argument("--duration-seconds", type=int, default=86_400)
    parser.add_argument("--retry-grace-seconds", type=int, default=300)
    args = parser.parse_args()
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPOSITORY_ROOT, text=True).strip()
    if args.mode == "replay":
        if args.source_capture_root is None or args.source_summary is None:
            parser.error("replay requires --source-capture-root and --source-summary")
        report = replay_accepted_capture(args.source_capture_root, args.source_summary,
                                         args.output_root, commit)
    else:
        if args.source_capture_root is not None or args.source_summary is not None:
            parser.error("live mode does not accept historical capture arguments")
        report = run_live_shadow(args.output_root, duration_seconds=args.duration_seconds,
                                 integration_commit=commit,
                                 retry_grace_seconds=args.retry_grace_seconds)
    import json
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
