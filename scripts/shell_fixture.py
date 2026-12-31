"""Locate installed shells without mistaking Windows' WSL launcher for Bash."""
import os
from pathlib import Path
import shutil


def executable(shell):
    if os.name == "nt" and shell == "bash":
        git = shutil.which("git")
        if git:
            root = Path(git).resolve().parent.parent
            for relative in ("bin/bash.exe", "usr/bin/bash.exe"):
                candidate = root / relative
                if candidate.is_file():
                    return str(candidate)
    return shutil.which(shell)
