"""T6 D14 re-verification harness (fresh clone of 68e8d13, private venv)."""
import os, signal, subprocess, sys, time, glob, shutil, json
CL = "/workspace/audit/d14_68e8d13/clone"
V = "/workspace/audit/venv_d14_68e8d13/bin/python"
V310 = "/workspace/audit/venv_d14_68e8d13_py310/bin/python"
OUT = "/workspace/audit/d14_68e8d13/out"
os.makedirs(OUT, exist_ok=True)
CHROMEPAT = ("scoped_dir", ".com.google.Chrome", "com.google.Chrome", ".org.chromium")

def tmp_hm():
    return set(f for f in os.listdir("/tmp") if f.startswith("hm-"))

def tmp_chrome():
    return set(f for f in os.listdir("/tmp") if f.startswith(CHROMEPAT))

def chrome_procs():
    r = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()[1:]
    out = {}
    for l in r:
        parts = l.split(None, 1)
        if len(parts) < 2:
            continue
        pid, args = int(parts[0]), parts[1]
        low = args.lower()
        if "chrome" in low and "--headless" in low:
            out[pid] = args
    return out

def mine(procs, newdirs, P):
    return [p for p, a in procs.items() if any(("/tmp/" + d) in a for d in newdirs) or (P and P in a)]

def in_P(P):
    if not P or not os.path.isdir(P):
        return []
    return [f for f in os.listdir(P) if f.startswith(CHROMEPAT + ("hm-",))]

def dir_info(path):
    if not os.path.exists(path):
        return dict(exists=False)
    files = [os.path.join(r, f) for r, ds, fs in os.walk(path) for f in ds + fs]
    sz = subprocess.run(["du", "-sb", path], capture_output=True, text=True).stdout.split()[0]
    return dict(exists=True, entries_inside=len(files), bytes=int(sz) if sz.isdigit() else sz, empty=len(files) == 0 and int(sz or 0) == 0)

def mkP(n):
    if n <= 40:
        base = "/tmp/t6d14-"
        P = base + ("L" * (n - len(base)))
    else:
        base = "/workspace/audit/d14_68e8d13/"
        P = base + ("L" * (n - len(base)))
    os.makedirs(P, exist_ok=True)
    assert len(P) == n, (P, len(P), n)
    return P

rows = []

def snap():
    return tmp_hm(), tmp_chrome(), chrome_procs()

def report(tag, P, before, after, extra=""):
    nh = sorted(after[0] - before[0])
    nc = sorted(after[1] - before[1])
    newp = set(after[2]) - set(before[2])
    my = mine({p: after[2][p] for p in newp}, nh, P)
    leftover_detail = {d: dir_info("/tmp/" + d) for d in nh}
    row = dict(
        tag=tag,
        tmpdir=P,
        tmpdir_len=len(P) if P else None,
        new_tmp_hm=nh,
        new_tmp_hm_r=[d for d in nh if d.startswith("hm-r-")],
        leftover_detail=leftover_detail,
        new_tmp_chrome=len(nc),
        new_tmp_chrome_names=nc,
        chrome_in_private_tmpdir=in_P(P),
        new_chrome_procs_total=len(newp),
        new_chrome_procs_mine=len(my),
        chrome_procs_before=len(before[2]),
        chrome_procs_after=len(after[2]),
        extra=extra,
    )
    rows.append(row)
    print(json.dumps(row))
    sys.stdout.flush()
    return my

def env_for(P, py=None):
    env = {**os.environ}
    env["TMPDIR"] = P
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_ADDOPTS"] = "-p no:cacheprovider"
    return env

def run_pytest(tag, target, P, py=None, junit=None):
    python = py or V
    b = snap()
    env = env_for(P)
    cmd = [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", target]
    if junit:
        cmd.append(f"--junitxml={junit}")
    if tag.endswith("full_repo") or "full_repo" in tag or tag.startswith("c_") or tag.startswith("e_"):
        cmd = [python, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"]
        if junit:
            cmd.append(f"--junitxml={junit}")
    with open(f"{OUT}/{tag}.log", "w") as f:
        r = subprocess.run(cmd, cwd=CL, env=env, stdout=f, stderr=subprocess.STDOUT)
    time.sleep(1)
    a = snap()
    tail = open(f"{OUT}/{tag}.log").read().strip().splitlines()[-1]
    report(tag, P, b, a, f"rc={r.returncode} {tail}")

def signal_run(tag, sig, group=True):
    P = mkP(29)
    b = snap()
    env = env_for(P)
    logf = open(f"{OUT}/{tag}.log", "w")
    pr = subprocess.Popen(
        [V, "-m", "pytest", "-q", "-p", "no:cacheprovider", "app/tests/test_app_ui_headless.py"],
        cwd=CL,
        env=env,
        stdout=logf,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        preexec_fn=lambda: (signal.signal(signal.SIGINT, signal.SIG_DFL), signal.signal(signal.SIGTERM, signal.SIG_DFL)),
    )
    t0 = time.time()
    during_dirs = []
    while time.time() - t0 < 30:
        during_dirs = [d for d in tmp_hm() - b[0] if os.path.exists(f"/tmp/{d}") and glob.glob(f"/tmp/{d}/**/DevToolsActivePort", recursive=True)]
        if during_dirs:
            break
        time.sleep(0.05)
    time.sleep(0.4 if sig != signal.SIGKILL else 0.05)
    during_dirs_all = sorted(tmp_hm() - b[0])
    during_procs = [a_ for a_ in chrome_procs().values() if any("/tmp/" + d in a_ for d in during_dirs_all)]
    during_launch = []
    for d in during_dirs_all:
        try:
            during_launch.extend(os.listdir("/tmp/" + d))
        except FileNotFoundError:
            pass
    started = bool(during_dirs)
    if group:
        os.killpg(pr.pid, sig)
    else:
        pr.send_signal(sig)
    try:
        rc = pr.wait(30)
    except subprocess.TimeoutExpired:
        rc = "timeout"
    logf.close()
    time.sleep(3)
    a = snap()
    tail = (open(f"{OUT}/{tag}.log").read().strip().splitlines() or [""])[-1]
    extra = (
        f"signal={sig.name} to {'process group' if group else 'pytest pid'}; rc={rc}; "
        f"chrome_started={started}; during: new hm dirs={during_dirs_all}, launch dirs inside={during_launch}, "
        f"my chrome procs={len(during_procs)}; log tail={tail[:80]}"
    )
    my = report(tag, P, b, a, extra)
    leftovers = []
    for p in my:
        try:
            os.kill(p, signal.SIGKILL)
        except Exception:
            pass
    for d in sorted(set(a[0]) - set(b[0])):
        info = dir_info("/tmp/" + d)
        info.update(tag=tag, leftover=d)
        leftovers.append(info)
        print(json.dumps(info))
        sys.stdout.flush()
        shutil.rmtree("/tmp/" + d, ignore_errors=True)
    # also clean chrome leftovers we created
    for d in sorted(set(a[1]) - set(b[1])):
        shutil.rmtree("/tmp/" + d, ignore_errors=True)
    shutil.rmtree(P, ignore_errors=True)
    return leftovers

mode = sys.argv[1]
if mode == "a":
    lens = [int(x) for x in sys.argv[2:]] or [24, 26, 29, 97]
    for n in lens:
        P = mkP(n)
        run_pytest(f"a_len{n}_headless", "app/tests/test_app_ui_headless.py", P)
        run_pytest(f"a_len{n}_apptests", "app/tests", P)
        shutil.rmtree(P, ignore_errors=True)
elif mode == "b":
    signal_run("b_sigterm_group_1", signal.SIGTERM)
    signal_run("b_sigterm_group_2", signal.SIGTERM)
    signal_run("b_sigterm_group_3", signal.SIGTERM)
    signal_run("b_sigterm_group_4", signal.SIGTERM)
    signal_run("b_sigterm_pid_only", signal.SIGTERM, group=False)
    signal_run("b_sigint_group", signal.SIGINT)
    signal_run("b_sigkill_pid_info", signal.SIGKILL, group=False)
elif mode == "c":
    P = mkP(29)
    run_pytest("c_full_repo", ".", P, junit=f"{OUT}/junit_68e8d13.xml")
    shutil.rmtree(P, ignore_errors=True)
elif mode == "e":
    P = mkP(29)
    run_pytest("e_full_repo_py310", ".", P, py=V310, junit=f"{OUT}/junit_68e8d13_py310.xml")
    shutil.rmtree(P, ignore_errors=True)
else:
    raise SystemExit(f"unknown mode {mode}")
json.dump(rows, open(f"{OUT}/rows_{mode}.json", "w"), indent=1)
print("WROTE", f"{OUT}/rows_{mode}.json", "n=", len(rows), file=sys.stderr)
