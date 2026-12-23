"""
Tests for the Chromium cleanup after a workout push.

push_payload_via_selenium() drives Chromium inside the Flask process itself, and
driver.quit() doesn't reliably close it (see test_garmin_sync.py). The push
snapshots its descendants before close() and kills whatever it started that is
still running afterwards. Linux-only: the process walk reads /proc.
"""
import os
import subprocess
import sys

import pytest

from garmin_connect_api import _kill_leftovers, _own_session_descendants

pytestmark = pytest.mark.skipif(not os.path.isdir('/proc/self'), reason='needs Linux /proc')


def _is_alive(pid):
    """True if pid exists and isn't a zombie (a killed child stays <defunct> until reaped)."""
    try:
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except OSError:
        return False


def test_finds_grandchildren_and_kills_orphans():
    before = _own_session_descendants()
    # A "launcher" (like chromedriver) with a child (like Chromium) that outlives it.
    launcher = subprocess.Popen(['sh', '-c', 'sleep 60 & echo $!; sleep 60'],
                                stdout=subprocess.PIPE, text=True)
    grandchild = int(launcher.stdout.readline())
    at_close = _own_session_descendants()
    assert {launcher.pid, grandchild} <= at_close

    launcher.kill()  # close(): the launcher goes, its child is orphaned
    launcher.wait()
    assert _is_alive(grandchild)

    _kill_leftovers(before, at_close)
    for _ in range(50):
        if not _is_alive(grandchild):
            break
        subprocess.run(['sleep', '0.05'])
    assert not _is_alive(grandchild)


def test_leaves_preexisting_and_other_session_processes_alone():
    existing = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    sync_like = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],
                                 start_new_session=True)
    try:
        before = _own_session_descendants()
        assert existing.pid in before
        at_close = _own_session_descendants()
        assert sync_like.pid not in at_close

        _kill_leftovers(before, at_close)
        assert existing.poll() is None and sync_like.poll() is None
    finally:
        existing.kill()
        sync_like.kill()
        existing.wait()
        sync_like.wait()
