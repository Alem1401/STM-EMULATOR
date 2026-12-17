"""Regression: build + run every example headless (2 at a time) and print a one-line verdict each."""
import glob, json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARGS = {"ex03_button_exti.c": ["--press", "PA0@1.0-1.2", "--press", "PA0@2.0-2.3"],
        "ex08_rtos_button_semaphore.c": ["--press", "PA0@1.0-1.2", "--press", "PA0@2.0-2.3"],
        "_bugs/bug2_rtos_isr_priority0.c": ["--press", "PA0@1.0-1.2"],
        "hal_f401_inputs.c": ["--press", "PA0@0.5-0.7", "--set", "PB0=1@1.0"]}
EXPECT_STOP = {"ex10_common_mistakes.c", "_bugs/bug2_rtos_isr_priority0.c", "_bugs/bug3_task_return_message.c"}


def run(f):
    rel = os.path.relpath(f, os.path.join(ROOT, "examples")).replace("\\", "/")
    try:
        r = subprocess.run([sys.executable, "-m", "sim.headless", f, "--seconds", "2.5", "--json", *ARGS.get(rel, [])],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=720)
    except subprocess.TimeoutExpired:
        return rel, "CRASH", "Headless run timed out."
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return rel, "CRASH", (r.stdout + r.stderr)[-2000:]
    if r.returncode or d.get("renode_error"):
        return rel, "CRASH", d.get("renode_error", f"Headless run exited with code {r.returncode}.") + "\n" + d.get("renode_log", r.stderr)[-2000:]
    if not d["build_ok"]:
        return rel, "BUILD FAILED", d["diags"][0]["msg"] if d["diags"] else ""
    active = [k for k, v in d["pins"].items() if len(v) > 1]
    stop = d.get("emu_msg")
    verdict = "ok" if ((rel in EXPECT_STOP) == bool(stop or d["final_func"] in ("Error_Handler", "Default_Handler"))) else "CHECK"
    return rel, verdict, f"pins changing: {', '.join(sorted(active)) or '-'}" + (f" | stopped: {stop}" if stop else "")


if __name__ == "__main__":
    files = sorted(glob.glob(os.path.join(ROOT, "examples", "*.c")) + glob.glob(os.path.join(ROOT, "examples", "_bugs", "*.c")))
    failed = False
    with ThreadPoolExecutor(2) as ex:
        for rel, verdict, info in ex.map(run, files):
            print(f"{verdict:32s} {rel:36s} {info}", flush=True)
            failed |= verdict != "ok"
    sys.exit(int(failed))
