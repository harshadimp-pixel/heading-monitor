"""T6 D14 verification harness (fresh clone of d14 @ b1be52e, private venv)."""
import os, signal, subprocess, sys, time, glob, shutil, json
CL="/workspace/audit/d14/clone"; V="/workspace/audit/venv_clean/bin/python"; OUT="/workspace/audit/d14/out"
os.makedirs(OUT, exist_ok=True)
CHROMEPAT=("scoped_dir",".com.google.Chrome","com.google.Chrome",".org.chromium")
def tmp_hm(): return set(f for f in os.listdir("/tmp") if f.startswith("hm-"))
def tmp_chrome(): return set(f for f in os.listdir("/tmp") if f.startswith(CHROMEPAT))
def chrome_procs():
    r=subprocess.run(["ps","-eo","pid,args"],capture_output=True,text=True).stdout.splitlines()[1:]
    return {int(l.split(None,1)[0]): l.split(None,1)[1] for l in r if "chrome" in l.split(None,1)[1].lower() and "--headless" in l}
def mine(procs, newdirs, P):
    return [p for p,a in procs.items() if any(("/tmp/"+d) in a for d in newdirs) or (P and P in a)]
def in_P(P):
    if not P or not os.path.isdir(P): return []
    return [f for f in os.listdir(P) if f.startswith(CHROMEPAT+("hm-",))]
def mkP(n):
    if n==29:
        import random,string; P="/workspace/audit/d14/tmp."+"".join(random.choice(string.ascii_letters) for _ in range(4)); os.makedirs(P); assert len(P)==29,P; return P
    base="/workspace/audit/d14/" if n>40 else "/tmp/t6d14-"
    P=base+"L"*(n-len(base)); os.makedirs(P); assert len(P)==n; return P
rows=[]
def snap(): return tmp_hm(), tmp_chrome(), chrome_procs()
def report(tag, P, before, after, extra=""):
    nh=sorted(after[0]-before[0]); nc=sorted(after[1]-before[1])
    newp=set(after[2])-set(before[2])
    my=mine({p:after[2][p] for p in newp}, nh, P)
    row=dict(tag=tag, tmpdir=P, tmpdir_len=len(P) if P else None, new_tmp_hm=nh, new_tmp_chrome=len(nc),
             chrome_in_private_tmpdir=in_P(P), new_chrome_procs_total=len(newp), new_chrome_procs_mine=len(my),
             chrome_procs_before=len(before[2]), chrome_procs_after=len(after[2]), extra=extra)
    rows.append(row); print(json.dumps(row)); sys.stdout.flush()
    return my
def run_pytest(tag, target, P):
    b=snap()
    env={**os.environ}; env["TMPDIR"]=P
    with open(f"{OUT}/{tag}.log","w") as f:
        r=subprocess.run([V,"-m","pytest","-q","-p","no:cacheprovider",target],cwd=CL,env=env,stdout=f,stderr=subprocess.STDOUT)
    time.sleep(1)
    a=snap(); tail=open(f"{OUT}/{tag}.log").read().strip().splitlines()[-1]
    report(tag,P,b,a,f"rc={r.returncode} {tail}")
def signal_run(tag, sig, group=True):
    P=mkP(29); b=snap()
    env={**os.environ,"TMPDIR":P}
    pr=subprocess.Popen([V,"-m","pytest","-q","-p","no:cacheprovider","app/tests/test_app_ui_headless.py"],cwd=CL,env=env,
        stdout=open(f"{OUT}/{tag}.log","w"),stderr=subprocess.STDOUT,start_new_session=True,
        preexec_fn=lambda:(signal.signal(signal.SIGINT,signal.SIG_DFL),signal.signal(signal.SIGTERM,signal.SIG_DFL)))
    t0=time.time(); during=0
    while time.time()-t0<30:
        live=[d for d in tmp_hm()-b[0] if os.path.exists(f"/tmp/{d}") and glob.glob(f"/tmp/{d}/**/DevToolsActivePort",recursive=True)]
        if live: break
        time.sleep(0.05)
    time.sleep(0.4 if sig!=signal.SIGKILL else 0.05)
    during_dirs=sorted(tmp_hm()-b[0]); during_procs=len([1 for a_ in chrome_procs().values() if any("/tmp/"+d in a_ for d in during_dirs)]); during_launch=[x for d in during_dirs for x in os.listdir("/tmp/"+d)] if during_dirs else []
    if group: os.killpg(pr.pid, sig)
    else: pr.send_signal(sig)
    try: rc=pr.wait(30)
    except subprocess.TimeoutExpired: rc="timeout"
    time.sleep(3)
    a=snap(); tail=(open(f"{OUT}/{tag}.log").read().strip().splitlines() or [""])[-1]
    my=report(tag,P,b,a,f"signal={sig.name} to {'process group' if group else 'pytest pid'}; rc={rc}; during: new hm dirs={during_dirs}, launch dirs inside={during_launch}, my chrome procs={during_procs}; log tail={tail[:80]}")
    # own cleanup of anything left
    for p in my:
        try: os.kill(p,signal.SIGKILL)
        except Exception: pass
    for d in sorted(set(a[0])-set(b[0])):
        files=[os.path.join(r,f) for r,ds,fs in os.walk("/tmp/"+d) for f in ds+fs]
        sz=subprocess.run(["du","-sb","/tmp/"+d],capture_output=True,text=True).stdout.split()[0]
        print(json.dumps(dict(tag=tag,leftover=d,entries_inside=len(files),bytes=int(sz),sample=files[:5])));sys.stdout.flush()
        shutil.rmtree("/tmp/"+d,ignore_errors=True)
    shutil.rmtree(P,ignore_errors=True)
mode=sys.argv[1]
if mode=="a":
    for n in [int(x) for x in sys.argv[2:]] or (24,26,29,97):
        P=mkP(n)
        run_pytest(f"a_len{n}_headless","app/tests/test_app_ui_headless.py",P)
        run_pytest(f"a_len{n}_apptests","app/tests",P)
        shutil.rmtree(P,ignore_errors=True)
elif mode=="b2":
    signal_run("b2_sigterm_group_1",signal.SIGTERM)
    signal_run("b2_sigterm_group_2",signal.SIGTERM)
    signal_run("b2_sigint_group",signal.SIGINT)
elif mode=="b3":
    signal_run("b3_sigkill_pid_info",signal.SIGKILL,group=False)
elif mode=="b":
    signal_run("b_sigterm_group_1",signal.SIGTERM)
    signal_run("b_sigterm_group_2",signal.SIGTERM)
    signal_run("b_sigterm_pid_only",signal.SIGTERM,group=False)
    signal_run("b_sigint_group",signal.SIGINT)
    signal_run("b_sigkill_pid_info",signal.SIGKILL,group=False)
elif mode=="c":
    P=mkP(29); b=snap(); env={**os.environ,"TMPDIR":P}
    with open(f"{OUT}/c_full_repo.log","w") as f:
        r=subprocess.run([V,"-m","pytest","-q","-rs","-p","no:cacheprovider",f"--junitxml={OUT}/junit_b1be52e.xml"],cwd=CL,env=env,stdout=f,stderr=subprocess.STDOUT)
    time.sleep(1); a=snap()
    report("c_full_repo",P,b,a,f"rc={r.returncode} {open(f'{OUT}/c_full_repo.log').read().strip().splitlines()[-1]}")
    shutil.rmtree(P,ignore_errors=True)
json.dump(rows,open(f"{OUT}/rows_{mode}.json","w"),indent=1)
