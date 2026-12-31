"""Canonical filesystem locations used across Libertarium.

`LIBERTARIUM_HOME` exists primarily for portable installs, tests, and managed
deployments. The historical default remains `~/.libertarium`.
"""
from __future__ import annotations

import os
from pathlib import Path


def user_data_dir() -> Path:
    configured = os.environ.get("LIBERTARIUM_HOME", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".libertarium"


def state_dir(*parts: str) -> Path:
    return user_data_dir().joinpath("state", *parts)


def runs_dir(*parts: str) -> Path:
    return user_data_dir().joinpath("runs", *parts)


def library_dir(*parts: str) -> Path:
    return user_data_dir().joinpath("library", *parts)


def config_file(name: str) -> Path:
    return user_data_dir() / name
