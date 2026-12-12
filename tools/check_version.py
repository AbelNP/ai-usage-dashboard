"""確認 Git 標籤（例如 v1.41.0）和程式裡的 __version__ 一致，避免發錯版。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(tag: str) -> int:
    text = (ROOT / "quota_monitor" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    version = m.group(1) if m else ""
    want = tag.removeprefix("refs/tags/").removeprefix("v")
    if version != want:
        print(f"版本不一致：標籤是 {tag}，程式是 {version}")
        return 1
    print(f"版本一致：{version}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
