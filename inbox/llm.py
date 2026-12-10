"""Talking to models: Ollama chat calls, DSPy language models, and the shared-GPU lock."""
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.request

from . import config

GPU_LOCK = os.environ.get("GPU_LOCK_FILE") or str(config.ROOT.parent / "gpu.lock")
# Other lock files to respect (read only, never written), separated by ";". Set in .env, e.g. a lock another
# program on the same PC takes while it uses the GPU.
config.load_dotenv()
EXTRA_LOCKS = [p for p in os.environ.get("EXTRA_GPU_LOCKS", "").split(";") if p.strip()]
RELEASE_GAP = int(os.environ.get("GPU_RELEASE_GAP", "30"))   # seconds to leave the GPU free after a job
# Turn-taking: after this project releases the lock it may not take it again until a different holder has had
# it, or it has stayed free for FAIR_WAIT seconds. Remembered across processes in the state folder.
FAIR_WAIT = int(os.environ.get("GPU_FAIR_WAIT", "300"))


def _turn_file():
    config.RUNTIME.mkdir(parents=True, exist_ok=True)
    return config.RUNTIME / "gpu_turn.json"


def _turn():
    try:
        return json.loads(_turn_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"released_at": 0, "other_seen": True}


def _save_turn(t):
    _turn_file().write_text(json.dumps(t), encoding="utf-8")
# Other jobs that use the GPU. Seeing one of these running means wait, even without a lock file.
GPU_JOBS = ("replay_eval", "train_", "ComfyUI", "main.py --listen")


USED_MODELS = set()      # models this process has called, so unload_models() only unloads its own


def chat(model, messages, temperature=0.0, num_predict=700, fmt=None, think=False, timeout=600):
    """One Ollama chat call. Returns (text, seconds)."""
    USED_MODELS.add(model)
    body = {"model": model, "messages": messages, "stream": False, "think": think,
            "options": {"temperature": temperature, "num_predict": num_predict, "seed": config.SEED}}
    if fmt:
        body["format"] = fmt
    req = urllib.request.Request(config.OLLAMA_URL + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)
    return out["message"]["content"], time.perf_counter() - t0


def dspy_lm(model, temperature=0.0, max_tokens=700):
    """A DSPy LM for an Ollama model. Thinking is off so every model answers the same way."""
    import dspy

    USED_MODELS.add(model)
    return dspy.LM("ollama_chat/" + model, api_base=config.OLLAMA_URL, api_key="", temperature=temperature,
                   max_tokens=max_tokens, cache=False, think=False)


# ------------------------------------------------------------------------------------------------ GPU lock

def _alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def other_gpu_jobs():
    """Command lines of other running GPU jobs (training, ComfyUI, other projects' evaluations)."""
    mine = {os.getpid(), os.getppid()}
    try:
        if sys.platform == "win32":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
                                 capture_output=True, text=True, timeout=60).stdout
        else:
            out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True).stdout.replace(" ", "\t", 1)
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition("\t")
        if not pid.isdigit() or int(pid) in mine or "inbox-assistant" in cmd or "Get-CimInstance" in cmd:
            continue
        c = cmd.strip()
        exe = (c[1:].split('"', 1)[0] if c.startswith('"') else c.split(" ", 1)[0]).replace("\\", "/").lower()
        if exe.endswith(("bash.exe", "/sh", "/bash", "powershell.exe", "pwsh.exe", "cmd.exe", "timeout.exe")):
            continue          # a shell wrapping some other command, not a GPU job itself
        if any(j in cmd for j in GPU_JOBS):
            found.append(cmd[:160])
    return found


def _lock_holder():
    try:
        with open(GPU_LOCK, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    try:
        info = json.loads(text)
    except ValueError:
        return text.strip() or "unknown"
    if isinstance(info, dict) and isinstance(info.get("pid"), int) and not _alive(info["pid"]):
        return None              # stale: the process that took it is gone
    return info


@contextlib.contextmanager
def gpu_job(what, wait=True, poll=20):
    """Hold the shared GPU lock for the length of a GPU job. Waits while someone else holds it."""
    if os.environ.get("SKIP_GPU_LOCK") == "1":
        yield
        return
    told = False
    rec = {"plan": 3, "project": "inbox-assistant-demo", "job": what, "pid": os.getpid()}
    while True:
        holder, others = _lock_holder(), other_gpu_jobs()
        others += [f"lock {p}" for p in EXTRA_LOCKS if os.path.exists(p)]
        turn = _turn()
        if holder is not None and not (isinstance(holder, dict) and holder.get("plan") == 3) and not turn["other_seen"]:
            turn["other_seen"] = True
            _save_turn(turn)
        if (config.RUNTIME / "GPU_HOLD").exists():
            others.append("held by hand (.assistant/GPU_HOLD): waiting for other projects' turns")
        free_for = time.time() - turn["released_at"]
        if holder is None and not turn["other_seen"] and free_for < FAIR_WAIT:
            others.append(f"my turn is over: waiting for another project to use the GPU, or "
                          f"{int(FAIR_WAIT - free_for)} s more with it free")
        if holder is None and os.path.exists(GPU_LOCK):
            os.remove(GPU_LOCK)            # stale: the process that took it is gone
        if not others:
            try:
                # Exclusive create: if another project took the lock a moment ago, this fails instead of
                # overwriting theirs (the rule all the projects sharing this GPU follow).
                with open(GPU_LOCK, "x", encoding="utf-8") as f:
                    json.dump(dict(rec, started=time.strftime("%Y-%m-%d %H:%M:%S")), f)
                break
            except FileExistsError:
                holder = _lock_holder() or "another project"
        if not wait:
            raise RuntimeError(f"GPU busy: {holder or others}")
        if not told:
            print(f"GPU busy ({holder or others[0]}); waiting...", flush=True)
            told = True
        time.sleep(poll)
    try:
        yield
    finally:
        unload_models()
        try:
            info = json.load(open(GPU_LOCK, encoding="utf-8"))
            if info.get("pid") == os.getpid():
                os.remove(GPU_LOCK)
                _save_turn({"released_at": time.time(), "other_seen": False})
                time.sleep(RELEASE_GAP)   # let a waiting job take the GPU before this process asks again
        except (OSError, ValueError):
            pass


def unload_models():
    """Unload the models this job used (keep_alive 0), so the next user of the GPU starts clean.
    Models another project loaded are left alone."""
    try:
        with urllib.request.urlopen(config.OLLAMA_URL + "/api/ps", timeout=10) as r:
            loaded = [m["name"] for m in json.load(r).get("models", [])]
        mine = USED_MODELS | {m + ":latest" for m in USED_MODELS}
        names = [n for n in loaded if n in mine]
        for n in names:
            req = urllib.request.Request(config.OLLAMA_URL + "/api/generate", headers={"Content-Type": "application/json"},
                                         data=json.dumps({"model": n, "keep_alive": 0}).encode())
            urllib.request.urlopen(req, timeout=60).read()
    except OSError:
        pass
