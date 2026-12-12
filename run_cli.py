"""指令列版（aiud.exe）的進入點：PyInstaller 打包和直接執行都用這個檔案。

    python run_cli.py status --json
"""
import sys

from quota_monitor.cli import main

if __name__ == "__main__":
    sys.exit(main())
