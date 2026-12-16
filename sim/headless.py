"""
Build + run pasted STM32F401 code without the GUI and print what happened.

    python -m sim.headless examples/rtos_timer_two_tasks.c --seconds 4 [--press PA0@1-1.2] [--set PB0=1@0.5] [--json]
"""
import argparse, json, os, re, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import emu  # noqa: E402
from sim.build import build, find_gcc, tool  # noqa: E402
from sim.explain import explain  # noqa: E402


def symbols(elf):
    out = subprocess.run([tool(find_gcc(), "nm"), elf], capture_output=True, text=True).stdout
    return {p[2]: int(p[0], 16) for p in (l.split() for l in out.splitlines()) if len(p) == 3}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--press", action="append", default=[])
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--label", action="append", default=[], help="LED=PC13")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    files = {}
    for f in a.files:
        name = "main.c" if len(a.files) == 1 and f.endswith(".c") else os.path.basename(f)
        files[name] = open(f, encoding="utf-8", errors="replace").read()
    labels = dict(x.split("=", 1) for x in a.label)
    out_dir = os.path.join(ROOT, "build", f"headless_{os.getpid()}")
    emu.BUILD = out_dir                      # private Renode files too
    os.makedirs(out_dir, exist_ok=True)
    try:
        _run(a, files, labels, out_dir)
    finally:
        import shutil
        shutil.rmtree(out_dir, ignore_errors=True)


def _run(a, files, labels, out_dir):
    r = build(files, labels, out_dir=out_dir)
    result = {"build_ok": r["ok"], "diags": r["diags"], "issues": r["analysis"]["issues"], "notes": r["notes"]}
    if r["ok"]:
        syms = symbols(r["elf"])
        st = emu.parse_stimuli("blackpill", a.press, a.set)
        out = emu.run_renode("blackpill", r["elf"], a.seconds, st, False, None,
                             syms.get("emu_msg"), syms.get("emu_console"))
        open(os.path.join(emu.BUILD, "renode_log.txt"), "w", encoding="utf-8").write(out)
        fsyms, _ = emu.symbols(r["elf"])
        res = emu.analyse("blackpill", out, a.seconds, st, fsyms)
        msg = [l[7:] for l in out.splitlines() if l.startswith("EMUMSG ")]
        con = [bytes.fromhex(l[7:].strip()).decode("latin-1") for l in out.splitlines() if l.startswith("EMUOUT ")]
        result.update(pins=res["pins"], final_func=res["final_func"], warnings=res["warnings"], uart=res["uart"],
                      emu_msg=explain(msg[0])[0] if msg else None, printf=con[0] if con else "", renode_errors=res["errors"])
    if a.json:
        print(json.dumps(result, indent=1))
        return
    print("BUILD", "OK" if r["ok"] else "FAILED")
    for d in r["diags"]:
        print(f"  {d['sev']}: {d.get('file')}:{d.get('line')}: {d['msg']}\n      hint: {d.get('hint', '')}")
    for i in r["analysis"]["issues"]:
        print(f"  check[{i['sev']}] line {i['line']}: {i['msg']}")
    for n in r["notes"]:
        print("  note:", n)
    if r["ok"]:
        emu.print_timeline(res)
        if result["emu_msg"]:
            print("\n  SIMULATOR MESSAGE:", result["emu_msg"])
        if result["printf"]:
            print("\n  printf output:\n" + result["printf"])


if __name__ == "__main__":
    main()
