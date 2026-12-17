"""
Build + run pasted STM32F401 code without the GUI and print what happened.

    python -m sim.headless examples/ex07_rtos_two_tasks.c --seconds 4 [--press PA0@1-1.2] [--set PB0=1@0.5] [--json]
"""
import argparse, json, os, subprocess, sys, tempfile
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
    with tempfile.TemporaryDirectory(prefix="stm32-headless-") as out_dir:
        return _run(a, files, labels, out_dir)


def _run(a, files, labels, out_dir):
    r = build(files, labels, out_dir=out_dir)
    result = {"build_ok": r["ok"], "diags": r["diags"], "issues": r["analysis"]["issues"], "notes": r["notes"]}
    if r["ok"]:
        syms = symbols(r["elf"])
        st = emu.parse_stimuli("blackpill", a.press, a.set)
        try:
            out = emu.run_renode("blackpill", r["elf"], a.seconds, st, False, None,
                                 syms.get("emu_msg"), syms.get("emu_console"))
        except emu.RenodeError as e:
            result.update(renode_error=str(e), renode_log=e.output[-5000:])
            if a.json:
                print(json.dumps(result, indent=1))
            else:
                print(e.output[-5000:], file=sys.stderr)
                print(e, file=sys.stderr)
            return 1
        fsyms, _ = emu.symbols(r["elf"])
        res = emu.analyse("blackpill", out, a.seconds, st, fsyms)
        msg = [bytes.fromhex(l[7:]).split(b"\0", 1)[0].decode("utf-8", "replace")
               for l in out.splitlines() if l.startswith("EMUMSG ")]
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
    sys.exit(main())
