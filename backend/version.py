"""The app's version, shown in Settings → About"""
import os
import subprocess
from pathlib import Path


def app_version():
    """APP_VERSION, set when the image is built, else what git says about this
    checkout, without the tag's "v". None when neither is known"""
    version = os.getenv('APP_VERSION', '').strip()
    if not version:
        try:
            version = subprocess.run(
                ['git', 'describe', '--tags', '--always'], cwd=Path(__file__).parent,
                capture_output=True, text=True, timeout=5, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
    return version[1:] if version[:1] == 'v' and version[1:2].isdigit() else version


VERSION = app_version()
