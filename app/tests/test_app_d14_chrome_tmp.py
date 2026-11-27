"""D14: headless Chrome must start under a long $TMPDIR, and SIGTERM must not leak dirs or processes.

D14a: a $TMPDIR longer than ~24 characters used to nest hm-cdp-root-*/hm-cdp-*/tmp under it and push
Chrome's DevTools SingletonSocket past the 107-byte AF_UNIX limit (7/7 headless tests failed).
HeadlessPage now puts the launch dir under a short base (/tmp) and checks the planned socket length.

D14b: SIGTERM of the test process skipped atexit and left the launch dir plus the Chrome process
group. A SIGTERM handler now cleans those up (and prctl PR_SET_PDEATHSIG kills Chrome if the parent
dies). Tests track only the PID/pgid and directory they started — no pattern pkill.
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

import pytest

from . import _cdp
from ._cdp import (
    AF_UNIX_MAX,
    CHROME,
    LAUNCH_PREFIX,
    SHORT_BASE,
    HeadlessPage,
    _planned_len_for_base,
    _usable_base,
    planned_socket_len,
)

# Path-length tests run without Chrome; launch/SIGTERM tests skip when it is missing.
_NO_CHROME = CHROME is None


def _alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def _restore_tmp_env(saved):
    for key, val in saved.items():
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val
    tempfile.tempdir = None


def _long_tmpdir(parent, length=80):
    # parent is already short (under /tmp); nest a long name so len(TMPDIR) > 60.
    name = "x" * max(1, length - len(parent) - 1)
    path = os.path.join(parent, name)
    os.makedirs(path)
    return path


def test_usable_base_ignores_long_tmpdir_and_rejects_unusable_base():
    """No Chrome needed: a long $TMPDIR is not used, and a still-too-long base fails clearly."""
    saved = {k: os.environ.get(k) for k in ("TMPDIR", "TMP", "TEMP")}
    prev = _cdp.DEFAULT_PARENT
    wrapper = tempfile.mkdtemp(prefix="hm-d14-base-", dir="/tmp")
    try:
        long_tmp = _long_tmpdir(wrapper, 80)
        assert len(long_tmp) > 60
        os.environ["TMPDIR"] = os.environ["TMP"] = os.environ["TEMP"] = long_tmp
        tempfile.tempdir = None
        _cdp.DEFAULT_PARENT = None
        base = _usable_base(None)
        assert os.path.abspath(base) == os.path.abspath(SHORT_BASE)
        assert _planned_len_for_base(base) <= AF_UNIX_MAX

        # An explicit long parent is skipped in favour of /tmp rather than launching with a bad path.
        assert os.path.abspath(_usable_base(long_tmp)) == os.path.abspath(SHORT_BASE)

        with pytest.raises(RuntimeError, match="AF_UNIX"):
            _cdp._assert_socket_fits("/" + "a" * (AF_UNIX_MAX + 20))
    finally:
        _cdp.DEFAULT_PARENT = prev
        _restore_tmp_env(saved)
        import shutil
        shutil.rmtree(wrapper, ignore_errors=True)


@pytest.mark.skipif(_NO_CHROME, reason="no headless Chrome/Chromium available")
def test_launch_succeeds_when_tmpdir_is_long():
    """D14a: $TMPDIR > 60 characters still launches; files go under /tmp/hm-*, not the long TMPDIR."""
    wrapper = tempfile.mkdtemp(prefix="hm-d14-long-", dir="/tmp")
    saved = {k: os.environ.get(k) for k in ("TMPDIR", "TMP", "TEMP")}
    prev = _cdp.DEFAULT_PARENT
    box = None
    pid = None
    try:
        long_tmp = _long_tmpdir(wrapper, 80)
        assert len(long_tmp) > 60
        os.environ["TMPDIR"] = os.environ["TMP"] = os.environ["TEMP"] = long_tmp
        tempfile.tempdir = None
        _cdp.DEFAULT_PARENT = None
        with HeadlessPage("about:blank") as page:
            assert page.eval("1+1") == 2
            box, pid = page.box, page.proc.pid
            assert os.path.dirname(box) == os.path.abspath(SHORT_BASE)
            assert os.path.basename(box).startswith(LAUNCH_PREFIX)
            assert planned_socket_len(page.chrome_tmp) <= AF_UNIX_MAX
            t0 = time.time()
            while not os.listdir(page.chrome_tmp) and time.time() - t0 < 10:
                time.sleep(0.1)
            assert os.listdir(page.chrome_tmp), "Chrome wrote nothing to its private TMPDIR"
            leaked = [n for n in os.listdir(long_tmp)
                      if n.startswith(("hm-", "scoped_dir", ".com.google.Chrome", "com.google.Chrome"))]
            assert leaked == [], f"Chrome files landed in the long TMPDIR: {leaked}"
        assert box and not os.path.exists(box)
        assert not _alive(pid)
        assert os.listdir(long_tmp) == []
    finally:
        _cdp.DEFAULT_PARENT = prev
        _restore_tmp_env(saved)
        if pid is not None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if box:
            import shutil
            shutil.rmtree(box, ignore_errors=True)
        import shutil
        shutil.rmtree(wrapper, ignore_errors=True)


@pytest.mark.skipif(_NO_CHROME, reason="no headless Chrome/Chromium available")
def test_sigterm_mid_run_leaves_no_dir_or_chrome_processes():
    """D14b: SIGTERM of a child that launched Chrome leaves no dir and no processes from that run."""
    parent = tempfile.mkdtemp(prefix="hm-d14-term-", dir="/tmp")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    code = (
        "import sys, time; sys.path.insert(0, %r); from app.tests._cdp import HeadlessPage;"
        "p = HeadlessPage('about:blank', parent=%r);"
        "print(p.proc.pid, p.box, flush=True);"
        "time.sleep(120)"
    ) % (root, parent)
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    pgid = box = None
    try:
        t0 = time.time()
        line = ""
        # Read the one line the child prints once Chrome is up.
        while time.time() - t0 < 60:
            if proc.poll() is not None:
                err = proc.stderr.read() if proc.stderr else ""
                raise AssertionError(f"child exited early rc={proc.returncode}: {err}")
            # Don't block forever: peek by using a short timeout via a short stdout read with select.
            import select
            r, _, _ = select.select([proc.stdout], [], [], 0.2)
            if r:
                line = proc.stdout.readline()
                if line:
                    break
        assert line, "child did not report pid and launch dir"
        parts = line.split()
        pgid = int(parts[0])
        box = parts[1]
        assert os.path.exists(box), "launch dir missing before SIGTERM"
        assert _alive(pgid), "Chrome group not running before SIGTERM"
        os.kill(proc.pid, signal.SIGTERM)
        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            raise AssertionError("child did not exit after SIGTERM")
        assert rc == -signal.SIGTERM or rc == 128 + signal.SIGTERM, f"unexpected child rc={rc}"
        # Give stragglers a moment; the handler should already have cleaned up.
        deadline = time.time() + 5
        while time.time() < deadline and (os.path.exists(box) or _alive(pgid)):
            time.sleep(0.1)
        assert not os.path.exists(box), f"launch dir left after SIGTERM: {box}"
        assert not _alive(pgid), f"Chrome process group {pgid} still alive after SIGTERM"
        assert os.listdir(parent) == [], f"leftovers in private parent: {os.listdir(parent)}"
    finally:
        if proc.poll() is None:
            try:
                os.kill(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if box:
            import shutil
            shutil.rmtree(box, ignore_errors=True)
        import shutil
        shutil.rmtree(parent, ignore_errors=True)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
