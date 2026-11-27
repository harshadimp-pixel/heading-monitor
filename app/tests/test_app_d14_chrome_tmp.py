"""D14: headless Chrome must start under a long $TMPDIR, and SIGTERM must not leak dirs or processes.

D14a: a $TMPDIR longer than ~24 characters used to nest hm-cdp-root-*/hm-cdp-*/tmp under it and push
Chrome's DevTools SingletonSocket past the 107-byte AF_UNIX limit (7/7 headless tests failed).
HeadlessPage now puts the launch dir under a short base (/tmp) and checks the planned socket length.

D14b: SIGTERM of the test process skipped atexit and left the launch dir plus the Chrome process
group. A SIGTERM handler now cleans those up (and prctl PR_SET_PDEATHSIG kills Chrome if the parent
dies). The headless module's /tmp/hm-r-* root is register_root()'d so the same handler removes it
(fixture teardown does not run on SIGTERM). Tests track only the PID/pgid and directory they
started — no pattern pkill.
"""
import os
import select
import shutil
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
    register_root,
    unregister_root,
)

# Path-length tests run without Chrome; launch/SIGTERM tests skip when it is missing.
_NO_CHROME = CHROME is None

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def _pid_exists(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _pids_touching(path):
    """PIDs whose cwd or cmdline contains this exact path. Read-only; does not signal anyone."""
    found = []
    path = os.path.abspath(path)
    try:
        entries = os.listdir("/proc")
    except OSError:
        return found
    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            cmdline = open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue
        if path in cmdline or cwd == path or cwd.startswith(path + os.sep):
            found.append(pid)
    return found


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


def _owned_wrapper(prefix):
    d = tempfile.mkdtemp(prefix=prefix, dir="/tmp")
    register_root(d)
    return d


def _drop_wrapper(d):
    if not d:
        return
    unregister_root(d)
    shutil.rmtree(d, ignore_errors=True)


def test_usable_base_ignores_long_tmpdir_and_rejects_unusable_base():
    """No Chrome needed: a long $TMPDIR is not used, and a still-too-long base fails clearly."""
    saved = {k: os.environ.get(k) for k in ("TMPDIR", "TMP", "TEMP")}
    prev = _cdp.DEFAULT_PARENT
    wrapper = _owned_wrapper("hm-d14-base-")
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
        _drop_wrapper(wrapper)


def test_register_root_is_removed_by_cleanup_all_and_rejects_tmp():
    """Registered parent/roots are removed by the SIGTERM/atexit cleanup; /tmp itself is refused."""
    d = tempfile.mkdtemp(prefix="hm-d14-reg-", dir="/tmp")
    register_root(d)
    open(os.path.join(d, "marker"), "w").close()
    try:
        _cdp._cleanup_all()
        assert not os.path.exists(d)
        with pytest.raises(ValueError, match="protected"):
            register_root("/tmp")
    finally:
        unregister_root(d)
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.skipif(_NO_CHROME, reason="no headless Chrome/Chromium available")
def test_launch_succeeds_when_tmpdir_is_long():
    """D14a: $TMPDIR > 60 characters still launches; files go under /tmp/hm-*, not the long TMPDIR."""
    wrapper = _owned_wrapper("hm-d14-long-")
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
            shutil.rmtree(box, ignore_errors=True)
        _drop_wrapper(wrapper)


@pytest.mark.skipif(_NO_CHROME, reason="no headless Chrome/Chromium available")
def test_sigterm_mid_run_leaves_no_dir_or_chrome_processes():
    """D14b: SIGTERM of a child that launched Chrome leaves no launch dir, no hm-r-* root, no processes."""
    code = (
        "import sys, time, tempfile; sys.path.insert(0, %r);"
        "from app.tests import _cdp;"
        "from app.tests._cdp import HeadlessPage, register_root;"
        "root = tempfile.mkdtemp(prefix='hm-r-', dir='/tmp');"
        "register_root(root); _cdp.DEFAULT_PARENT = root;"
        "p = HeadlessPage('about:blank');"
        "print(p.proc.pid, p.box, root, flush=True);"
        "time.sleep(120)"
    ) % (REPO,)
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    pgid = box = root = None
    try:
        t0 = time.time()
        line = ""
        while time.time() - t0 < 60:
            if proc.poll() is not None:
                err = proc.stderr.read() if proc.stderr else ""
                raise AssertionError(f"child exited early rc={proc.returncode}: {err}")
            r, _, _ = select.select([proc.stdout], [], [], 0.2)
            if r:
                line = proc.stdout.readline()
                if line:
                    break
        assert line, "child did not report pid, launch dir and hm-r-* root"
        parts = line.split()
        pgid, box, root = int(parts[0]), parts[1], parts[2]
        assert os.path.exists(box), "launch dir missing before SIGTERM"
        assert os.path.isdir(root) and os.path.basename(root).startswith("hm-r-"), root
        assert _alive(pgid), "Chrome group not running before SIGTERM"
        os.kill(proc.pid, signal.SIGTERM)
        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            raise AssertionError("child did not exit after SIGTERM")
        assert rc == -signal.SIGTERM or rc == 128 + signal.SIGTERM, f"unexpected child rc={rc}"
        deadline = time.time() + 5
        while time.time() < deadline and (os.path.exists(box) or os.path.exists(root) or _alive(pgid)):
            time.sleep(0.1)
        assert not os.path.exists(box), f"launch dir left after SIGTERM: {box}"
        assert not os.path.exists(root), f"hm-r-* root left after SIGTERM: {root}"
        assert not _alive(pgid), f"Chrome process group {pgid} still alive after SIGTERM"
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
            shutil.rmtree(box, ignore_errors=True)
        if root:
            shutil.rmtree(root, ignore_errors=True)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()


@pytest.mark.skipif(_NO_CHROME, reason="no headless Chrome/Chromium available")
def test_sigterm_of_headless_module_leaves_no_hm_r_root():
    """D14 residual: SIGTERM of pytest mid-run must remove the fixture's hm-r-* root (this run's path only)."""
    before = {n for n in os.listdir("/tmp") if n.startswith("hm-r-")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "app/tests/test_app_ui_headless.py::test_dashboard_renders_in_headless_chrome"],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    root = None
    tracked = []
    try:
        t0 = time.time()
        while time.time() - t0 < 30:
            now = {n for n in os.listdir("/tmp") if n.startswith("hm-r-")}
            for name in now - before:
                cand = os.path.join("/tmp", name)
                try:
                    kids = os.listdir(cand)
                except FileNotFoundError:
                    continue
                # Wait until Chrome has actually started, not just until the empty launch dir exists.
                started = any(
                    os.path.exists(os.path.join(cand, child, "profile", "DevToolsActivePort"))
                    for child in kids
                ) or bool(_pids_touching(cand))
                if started:
                    root = cand
                    break
            if root:
                break
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise AssertionError(f"pytest exited early rc={proc.returncode}: {out[-800:]}")
            time.sleep(0.05)
        assert root, "headless module did not create an hm-r-* root"
        tracked = _pids_touching(root)
        os.kill(proc.pid, signal.SIGTERM)
        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            try:
                os.kill(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=10)
            raise AssertionError("pytest did not exit after SIGTERM")
        assert rc == -signal.SIGTERM or rc == 128 + signal.SIGTERM, f"unexpected rc={rc}"
        deadline = time.time() + 5
        while time.time() < deadline and (os.path.exists(root) or any(_pid_exists(p) for p in tracked)):
            time.sleep(0.1)
        assert not os.path.exists(root), f"hm-r-* root left after SIGTERM: {root}"
        alive = [p for p in tracked if _pid_exists(p)]
        assert alive == [], f"processes from this run still alive: {alive}"
        after = {n for n in os.listdir("/tmp") if n.startswith("hm-r-")}
        leaked = after - before
        assert not leaked, f"new hm-r-* dirs left from this run: {sorted(leaked)}"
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
        for pid in tracked:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if root:
            shutil.rmtree(root, ignore_errors=True)
        if proc.stdout:
            proc.stdout.close()
