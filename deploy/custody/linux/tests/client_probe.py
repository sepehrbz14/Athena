#!/usr/bin/env python3
"""Synthetic CLI used only by the disposable Linux custody acceptance harness."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import sys

from crypto_bot.custody_ipc import CustodyIPCClient
from crypto_bot.data_custody import CustodyError


def main() -> int:
    if len(sys.argv) < 4:
        return 2
    socket_path, action, grant_path = sys.argv[1:4]
    grant = json.loads(Path(grant_path).read_text(encoding="utf-8"))
    try:
        if action == "admit":
            if len(sys.argv) != 5:
                return 2
            with CustodyIPCClient(socket_path) as client:
                result = client.admit(package_id=sys.argv[4], authorization=grant)
                print(json.dumps(result, sort_keys=True))
            return 0
        if action == "read":
            if len(sys.argv) != 6:
                return 2
            dataset_id, relative_path = sys.argv[4:6]
            with CustodyIPCClient(socket_path) as client:
                client.open_dataset(dataset_id=dataset_id, authorization=grant, period_role="development")
                try:
                    client.read_bytes("../manifest.json")
                    print("traversal unexpectedly succeeded", file=sys.stderr)
                    return 9
                except CustodyError as exc:
                    if exc.code != "RELATIVE_PATH_INVALID":
                        raise
                data = client.read_bytes(relative_path)
                print(base64.b64encode(data).decode("ascii"))
            return 0
        if action == "connect":
            with CustodyIPCClient(socket_path) as client:
                return 0
        return 2
    except CustodyError as exc:
        print(exc.code, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
