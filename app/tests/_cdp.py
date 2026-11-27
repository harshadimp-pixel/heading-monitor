"""Drive headless Chrome over the DevTools protocol with stdlib only (no Playwright needed).

Real wall clock (no --virtual-time-budget), so the page's staleness logic sees true time.
Readiness is polled explicitly via window.__hmProbe() with a bounded timeout; assertions run once
afterwards on a single DOM read.

D10 (Chrome temp leak): Chrome 156 headless writes ~36 MB per launch into $TMPDIR (scoped_dir*,
.com.google.Chrome.*, com.google.Chrome.*) and never removes it. Every launch gets ONE private
directory holding both the profile (--user-data-dir) and Chrome's TMPDIR. close() stops the whole
Chrome process group it started (terminate, wait, kill if needed) and then removes that directory;
an atexit hook repeats the cleanup for any page that was never closed.

D14 (test env): (a) that private directory is created under a short base (/tmp) with a short prefix,
ignoring a long $TMPDIR — a nested path under a long TMPDIR made Chrome's DevTools SingletonSocket
exceed the 107-byte AF_UNIX limit. The planned socket path is checked and a clear error is raised
if it would still be too long. (b) Chrome is started in its own process group with
prctl(PR_SET_PDEATHSIG, SIGKILL) so it dies if the test process dies; a SIGTERM handler cleans the
live pages (kill the group, remove the dir) and then re-raises SIGTERM. atexit remains as backup.
Private parent/roots created by tests (e.g. the headless module's /tmp/hm-r-* dir) must be
register_root()'d so the same SIGTERM/atexit path removes them; fixture teardown alone does not
run on SIGTERM. A SIGKILLed test process still cannot remove the directory (Chrome itself is
killed via PDEATHSIG).
"""
import atexit
import base64
import ctypes
import json
import os
import signal
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

CHROME = next((shutil.which(c) for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
LAUNCH_PREFIX = "hm-"              # short; launch dir is /tmp/hm-XXXXXX (D14a: no long-TMPDIR nesting)
SHORT_BASE = "/tmp"                # Chrome profile + TMPDIR always land here unless a short parent is given
AF_UNIX_MAX = 107                  # sockaddr_un.sun_path usable bytes (108 including trailing NUL)
# Chrome 156 writes $TMPDIR/.com.google.Chrome.<6 chars>/SingletonSocket
_SOCKET_TAIL = os.path.join(".com.google.Chrome.XXXXXX", "SingletonSocket")
_LIVE = set()                      # pages not yet closed; cleaned by the atexit / SIGTERM handlers
_OWNED_ROOTS = set()               # test-created parent dirs (hm-r-*, hm-d10-test-*, …) also cleaned then
DEFAULT_PARENT = None              # optional short override used by tests; ignored when it would be too long
_SIGTERM_INSTALLED = False
_PREV_SIGTERM = signal.SIG_DFL
_PROTECTED_ROOTS = {os.path.abspath("/"), os.path.abspath("/tmp"), os.path.abspath("/var/tmp")}


def chrome_env(tmpdir):
    """Environment for a Chrome launch whose temp files must land in tmpdir (not the system /tmp or $TMPDIR)."""
    return {**os.environ, "TMPDIR": tmpdir, "TMP": tmpdir, "TEMP": tmpdir}


def planned_socket_path(chrome_tmp):
    """Conservative DevTools SingletonSocket path Chrome would create under chrome_tmp."""
    return os.path.join(chrome_tmp, _SOCKET_TAIL)


def planned_socket_len(chrome_tmp):
    return len(planned_socket_path(chrome_tmp))


def _box_chrome_tmp(box):
    return os.path.join(box, "tmp")


def _planned_len_for_base(base, prefix=LAUNCH_PREFIX):
    box = os.path.join(base, prefix + "XXXXXX")
    return planned_socket_len(_box_chrome_tmp(box))


def _usable_base(explicit=None):
    """Pick a directory short enough for Chrome's AF_UNIX DevTools socket (D14a).

    An explicit parent or DEFAULT_PARENT is used only when the planned socket path fits;
    otherwise we fall back to SHORT_BASE (/tmp), ignoring a long $TMPDIR. Raises a clear
    error if even /tmp would be too long.
    """
    tried = []
    for base in (explicit, DEFAULT_PARENT, SHORT_BASE):
        if not base:
            continue
        base = os.path.abspath(base)
        if base in tried:
            continue
        tried.append(base)
        n = _planned_len_for_base(base)
        if n <= AF_UNIX_MAX:
            return base
    raise RuntimeError(
        f"Chrome DevTools socket path would exceed the {AF_UNIX_MAX}-byte AF_UNIX limit "
        f"(planned lengths: {', '.join(f'{b}={_planned_len_for_base(b)}' for b in tried)}). "
        f"Use a shorter directory for the Chrome profile (e.g. {SHORT_BASE})."
    )


def _assert_socket_fits(chrome_tmp):
    n = planned_socket_len(chrome_tmp)
    if n > AF_UNIX_MAX:
        raise RuntimeError(
            f"Chrome DevTools socket path would be {n} bytes, exceeding the "
            f"{AF_UNIX_MAX}-byte AF_UNIX limit: {planned_socket_path(chrome_tmp)}"
        )


def _chrome_preexec():
    """Linux: SIGKILL this process if its parent (the test runner) dies; keep our own session.

    start_new_session=True calls setsid() before this hook, so Chrome stays in its own
    process group and close() can killpg only the group it started.
    """
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        PR_SET_PDEATHSIG = 1
        libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGKILL))
        if os.getppid() == 1:
            os.kill(os.getpid(), signal.SIGKILL)
    except Exception:
        pass


def register_root(path):
    """Record a test-created parent/root so SIGTERM and atexit remove it (D14 residual).

    Fixture teardown does not run on SIGTERM, which left an empty /tmp/hm-r-* after every
    interrupted headless run. Only subdirectories of /tmp (never /tmp itself) may be registered.
    """
    if not path:
        raise ValueError("register_root requires a path")
    path = os.path.abspath(path)
    if path in _PROTECTED_ROOTS or path == os.path.abspath(SHORT_BASE):
        raise ValueError(f"refusing to register protected path {path}")
    if not path.startswith(os.path.abspath(SHORT_BASE) + os.sep):
        raise ValueError(f"register_root only accepts directories under {SHORT_BASE}: {path}")
    _OWNED_ROOTS.add(path)
    return path


def unregister_root(path):
    """Drop a root after a fixture has already removed it (normal teardown)."""
    if path:
        _OWNED_ROOTS.discard(os.path.abspath(path))


def _cleanup_live():
    """Close live HeadlessPage objects only (does not remove registered roots)."""
    for page in list(_LIVE):
        page.close()


def _cleanup_owned_roots():
    for path in list(_OWNED_ROOTS):
        shutil.rmtree(path, ignore_errors=True)
        _OWNED_ROOTS.discard(path)


def _cleanup_all():
    """Pages first, then registered parent/roots. Used by atexit and the SIGTERM handler."""
    _cleanup_live()
    _cleanup_owned_roots()


def _on_sigterm(signum, frame):
    """D14b: SIGTERM skips atexit; clean live Chrome groups, launch dirs and registered roots, then re-raise."""
    try:
        _cleanup_all()
    finally:
        prev = _PREV_SIGTERM
        if prev in (None, signal.SIG_DFL, signal.SIG_IGN) or prev is _on_sigterm:
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
        else:
            prev(signum, frame)


def _install_sigterm_handler():
    global _SIGTERM_INSTALLED, _PREV_SIGTERM
    if _SIGTERM_INSTALLED:
        return
    _PREV_SIGTERM = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, _on_sigterm)
    _SIGTERM_INSTALLED = True


atexit.register(_cleanup_all)
_install_sigterm_handler()


class _WS:
    def __init__(self, url):
        u = urllib.parse.urlparse(url)
        self.s = socket.create_connection((u.hostname, u.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        hdr = b""
        while b"\r\n\r\n" not in hdr:
            c = self.s.recv(1)
            if not c:
                raise ConnectionError("devtools handshake failed")
            hdr += c
        if b" 101 " not in hdr.split(b"\r\n")[0]:
            raise ConnectionError(hdr.decode(errors="replace"))
        self.next_id = 0

    def _recv_exact(self, n):
        b = b""
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise ConnectionError("closed")
            b += c
        return b

    def send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        n = len(data)
        hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else
                               bytes([0x80 | 126]) + struct.pack("!H", n) if n < 65536 else
                               bytes([0x80 | 127]) + struct.pack("!Q", n))
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        h = self._recv_exact(2)
        ln = h[1] & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._recv_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._recv_exact(8))[0]
        return json.loads(self._recv_exact(ln))

    def call(self, method, **params):
        self.next_id += 1
        mid = self.next_id
        self.send({"id": mid, "method": method, "params": params})
        while True:
            m = self.recv()
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m["result"]


class HeadlessPage:
    def __init__(self, url, width=1400, height=1800, timeout=15, parent=None):
        base = _usable_base(parent)
        self.box = tempfile.mkdtemp(prefix=LAUNCH_PREFIX, dir=base)
        self.tmp = os.path.join(self.box, "profile")                    # --user-data-dir
        self.chrome_tmp = _box_chrome_tmp(self.box)                     # Chrome's TMPDIR
        os.makedirs(self.tmp)
        os.makedirs(self.chrome_tmp)
        _assert_socket_fits(self.chrome_tmp)
        self.proc = None
        self.ws = None
        _LIVE.add(self)
        try:
            self.proc = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
                                          f"--user-data-dir={self.tmp}", "--remote-debugging-port=0",
                                          f"--window-size={width},{height}", url],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=chrome_env(self.chrome_tmp), start_new_session=True,
                                         preexec_fn=_chrome_preexec)
            self._connect(timeout)
        except BaseException:
            self.close()
            raise

    def _connect(self, timeout):
        port_file = os.path.join(self.tmp, "DevToolsActivePort")
        t0 = time.time()
        while not (os.path.exists(port_file) and open(port_file).read().strip()):
            if time.time() - t0 > timeout or self.proc.poll() is not None:
                raise RuntimeError("headless Chrome did not start DevTools")
            time.sleep(0.1)
        port = int(open(port_file).read().split()[0])
        page = None
        while page is None and time.time() - t0 < timeout:
            targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5).read())
            page = next((t for t in targets if t.get("type") == "page"), None)
            if page is None:
                time.sleep(0.1)
        if page is None:
            raise RuntimeError("headless Chrome exposed no page target")
        self.ws = _WS(page["webSocketDebuggerUrl"])

    def eval(self, expr):
        r = self.ws.call("Runtime.evaluate", expression=expr, returnByValue=True)
        return r["result"].get("value")

    def wait_for(self, expr, timeout=15.0, step=0.1):
        """Bounded readiness wait: poll a JS expression until truthy. Raises TimeoutError with the last value."""
        t0, last = time.time(), None
        while time.time() - t0 < timeout:
            try:
                last = self.eval(expr)
            except Exception as e:  # page still loading
                last = repr(e)
            if last and not isinstance(last, str):
                return last
            time.sleep(step)
        raise TimeoutError(f"page not ready after {timeout}s: {expr} -> {last!r}")

    def texts(self, ids):
        return self.eval("(" + json.dumps(ids) + ").reduce((o, id) => { const e = document.getElementById(id);"
                         " o[id] = e ? e.textContent : null; return o; }, {})")

    def screenshot(self, path):
        data = self.ws.call("Page.captureScreenshot", format="png")["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))

    def close(self):
        """Stop the Chrome process group this page started, then delete its private dir. Idempotent."""
        _LIVE.discard(self)
        if self.ws is not None:
            try:
                self.ws.s.close()
            except OSError:
                pass
            self.ws = None
        if self.proc is not None and self.proc.poll() is None:
            for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
                try:
                    os.killpg(self.proc.pid, sig)        # own session (start_new_session): only Chrome we started
                except ProcessLookupError:
                    break
                try:
                    self.proc.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
        if self.proc is not None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)   # stragglers (renderer/zygote) still in the group
            except (ProcessLookupError, PermissionError):
                pass
        for _ in range(20):                               # a dying child may still write for a moment
            shutil.rmtree(self.box, ignore_errors=True)
            if not os.path.exists(self.box):
                break
            time.sleep(0.1)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
