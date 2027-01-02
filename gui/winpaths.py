"""Path conversion at the WSL / native T3 boundary. Linux workers keep Linux paths."""
import os
import subprocess
from pathlib import Path, PureWindowsPath


def native_t3():
    return os.environ.get("FREEFALL_WINDOWS") == "1" and bool(os.environ.get("FREEFALL_T3_WINDOWS_HOME"))


def projects():
    return Path(os.environ["FREEFALL_T3_WINDOWS_HOME"] if native_t3() else Path.home()) / "Freefall"


def convert(flag, value):
    return subprocess.check_output(["wslpath", flag, str(value)], text=True, timeout=3).rstrip("\r\n")


def to_windows(path):
    return convert("-w", Path(path).resolve()) if native_t3() else str(path)


def to_linux(path):
    if path and native_t3() and PureWindowsPath(path).is_absolute():
        return convert("-u", path)
    return path


def same_workspace(windows_root, path):
    if native_t3():
        return PureWindowsPath(windows_root) == PureWindowsPath(to_windows(path))
    return Path(windows_root).resolve() == path
