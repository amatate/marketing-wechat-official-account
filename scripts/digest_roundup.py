#!/usr/bin/env python3
"""
DEPRECATED — 请改用 wechat.py CLI:

  python wechat.py fetch
  python wechat.py build
  python wechat.py preview
  python wechat.py publish --confirm
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    print("⚠️  digest_roundup.py 已废弃，转调 wechat.py …\n")
    steps = [
        [sys.executable, str(ROOT / "wechat.py"), "fetch"],
        [sys.executable, str(ROOT / "wechat.py"), "build"],
        [sys.executable, str(ROOT / "wechat.py"), "preview"],
    ]
    for cmd in steps:
        print("$", " ".join(cmd))
        rc = subprocess.call(cmd, cwd=ROOT)
        if rc != 0:
            sys.exit(rc)
    print("\n确认内容后发布: python wechat.py publish --confirm")


if __name__ == "__main__":
    main()
