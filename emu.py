"""
STM32 Bluepill / Blackpill emulator front-end for Renode.

  python emu.py bluepill  main.c                    # build + emulate 5 s
  python emu.py blackpill main.c --seconds 8
  python emu.py blackpill main.c --press PA0@1.0-2.5 # hold KEY button 1.0 s .. 2.5 s
  python emu.py blackpill main.c --set PB3=1@0.5     # drive an input pin
  python emu.py blackpill C:/path/CubeIDEProject     # uses Debug/*.elf built by CubeIDE
  python emu.py blackpill firmware.elf
  python emu.py bluepill  main.c --gui               # live Renode window instead of report

Produces build/result.html (animated replay of the LED + every GPIO pin) and a text timeline.
"""
import argparse, glob, json, os, re, subprocess, sys, tempfile, webbrowser
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")
fw = lambda p: p.replace("\\", "/")

RENODE_CANDIDATES = [r"C:\Program Files\Renode\renode.exe", "renode"]
GCC_GLOBS = [r"C:\ST\STM32CubeIDE_*\STM32CubeIDE\plugins\*gnu-tools-for-stm32*\tools\bin\arm-none-eabi-gcc.exe",
             r"C:\Program Files*\Arm GNU Toolchain*\*\bin\arm-none-eabi-gcc.exe"]

BOARDS = {
    "bluepill": dict(repl="bluepill.repl", cpu="cortex-m3", startup="startup_stm32f103.c", ld="stm32f103.ld",
                     define="STM32F103xB", cmsis="STM32F1xx", reset_hz=8_000_000, ports="ABCDEFG",
                     led_color="#38e86b", pcb="#1f4fa8", title="Bluepill (STM32F103C8)",
                     rcc_en=(0x40021018, {p: 2 + i for i, p in enumerate("ABCDEFG")}),
                     button=None),
    "blackpill": dict(repl="blackpill.repl", cpu="cortex-m4", startup="startup_stm32f4.c", ld="stm32f4.ld",
                      define="STM32F401xC", cmsis="STM32F4xx", reset_hz=16_000_000, ports="ABCDEH",
                      led_color="#3d9bff", pcb="#1b1b1f", title="Blackpill (STM32F401CCU6)",
                      rcc_en=(0x40023830, {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "H": 7}),
                      button="A0"),
}
GPIO_BASE = {"bluepill": {p: 0x40010800 + 0x400 * i for i, p in enumerate("ABCDEFG")},
             "blackpill": {p: 0x40020000 + 0x400 * i for i, p in enumerate("ABCDEFGH") if p in "ABCDEH"}}


def find_tool(cands):
    for c in cands:
        hits = sorted(glob.glob(c))
        if hits:
            return hits[-1]
        if not any(ch in c for ch in "*?") and (os.path.exists(c) or which(c)):
            return c
    return None


def which(name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        for ext in ("", ".exe", ".bat"):
            p = os.path.join(d, name + ext)
            if os.path.exists(p):
                return p
    return None


def cmsis_includes(family):
    incs = []
    for root in [os.path.expanduser(r"~\STM32Cube\Repository"), os.path.join(HERE, "cmsis")]:
        dev = sorted(glob.glob(os.path.join(root, "*", "Drivers", "CMSIS", "Device", "ST", family, "Include")))
        if dev:
            base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(dev[-1]))))
            incs += [dev[-1], os.path.join(base, "Core", "Include"), os.path.join(base, "Include")]
            break
    return [i for i in incs if os.path.isdir(i)]


def hal_root():
    hits = sorted(glob.glob(os.path.expanduser(r"~\STM32Cube\Repository\STM32Cube_FW_F4_V*")))
    return hits[-1] if hits else None


def hal_lib(gcc, flags, hal_dir):
    """Compile the STM32F4 HAL once into build/hal/libhal_f401.a and reuse it."""
    out_dir = os.path.join(BUILD, "hal")
    lib = os.path.join(out_dir, "libhal_f401.a")
    if os.path.exists(lib):
        return lib
    os.makedirs(out_dir, exist_ok=True)
    srcs = [s for s in glob.glob(os.path.join(hal_dir, "Drivers", "STM32F4xx_HAL_Driver", "Src", "*.c"))
            if "template" not in os.path.basename(s)]
    print(f"== First run: compiling {len(srcs)} HAL driver files (cached afterwards) ...")
    from concurrent.futures import ThreadPoolExecutor
    def cc(src):
        obj = os.path.join(out_dir, os.path.basename(src)[:-2] + ".o")
        r = subprocess.run([gcc, *[f for f in flags if f != "-g3"], "-Os", "-g", "-c", src, "-o", obj],
                           capture_output=True, text=True)
        return obj if r.returncode == 0 else None
    with ThreadPoolExecutor(8) as ex:
        objs = [o for o in ex.map(cc, srcs) if o]
    ar = gcc.replace("gcc.exe", "ar.exe")
    subprocess.run([ar, "rcs", lib, *objs], check=True)
    return lib


def parse_pin(s):
    m = re.fullmatch(r"P?([A-K])(\d{1,2})", s.strip().upper())
    if not m or int(m.group(2)) > 15:
        sys.exit(f"Bad pin name '{s}' (use e.g. PA0, PC13)")
    return m.group(1), int(m.group(2))


def build(board, sources, extra_defs):
    b = BOARDS[board]
    gcc = find_tool(GCC_GLOBS)
    if not gcc:
        sys.exit("arm-none-eabi-gcc not found (install STM32CubeIDE or Arm GNU Toolchain).")
    os.makedirs(BUILD, exist_ok=True)
    elf = os.path.join(BUILD, "app.elf")
    srcdirs = sorted({os.path.dirname(os.path.abspath(s)) for s in sources})
    has_startup = any(re.search(r"startup", os.path.basename(s), re.I) for s in sources)
    text = "".join(open(s, encoding="utf-8", errors="replace").read() for s in sources if s.endswith(".c"))
    uses_hal = board == "blackpill" and ("stm32f4xx_hal.h" in text or "HAL_" in text)
    flags = [f"-mcpu={b['cpu']}", "-mthumb", "-mfloat-abi=soft", "-O0", "-g3", "-std=gnu11",
             "-ffunction-sections", "-fdata-sections", f"-D{b['define']}", "-DUSE_EMULATOR",
             *[f"-D{d}" for d in extra_defs], *[f"-I{d}" for d in srcdirs]]
    extra = []
    if uses_hal:
        hal_dir = hal_root()
        if not hal_dir:
            sys.exit("Your code uses HAL but no STM32Cube_FW_F4 package was found in ~/STM32Cube/Repository.")
        hal_inc = [os.path.join(hal_dir, "Drivers", "STM32F4xx_HAL_Driver", "Inc")]
        # user's own stm32f4xx_hal_conf.h wins over the default one
        conf_dirs = [] if any(os.path.exists(os.path.join(d, "stm32f4xx_hal_conf.h")) for d in srcdirs) \
            else [os.path.join(HERE, "common", "f401")]
        flags += ["-DUSE_HAL_DRIVER", "-DEMU_HAL", *[f"-I{d}" for d in conf_dirs + hal_inc]]
        flags += [f"-I{d}" for d in cmsis_includes(b["cmsis"])]
        extra += [hal_lib(gcc, flags, hal_dir)]
        if not any(os.path.basename(s).startswith("system_stm32") for s in sources):
            extra.insert(0, os.path.join(hal_dir, "Drivers", "CMSIS", "Device", "ST", "STM32F4xx", "Source", "Templates", "system_stm32f4xx.c"))
        extra.insert(0, os.path.join(HERE, "common", "f401", "hal_support.c"))
        print("== HAL code detected: linking STM32F4 HAL drivers")
    else:
        flags += [f"-I{d}" for d in cmsis_includes(b["cmsis"])]
    cmd = [gcc, *flags,
           f"-L{os.path.join(HERE, 'common')}", f"-T{os.path.join(HERE, 'common', b['ld'])}",
           "-nostartfiles", "--specs=nano.specs", "--specs=nosys.specs", "-Wl,--gc-sections",
           *([] if has_startup else [os.path.join(HERE, "common", b["startup"])]),
           *sources, *[e for e in extra if e.endswith(".c")], "-o", elf,
           *[e for e in extra if e.endswith(".a")], "-lc", "-lm"]
    print("== Building", ", ".join(os.path.basename(s) for s in sources))
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    if out:
        print(out)
    if r.returncode != 0:
        write_html({"error": out or "build failed", "board": board, "title": b["title"],
                    "source": ", ".join(os.path.basename(s) for s in sources)})
        sys.exit("== BUILD FAILED (see errors above)")
    print("== Build OK")
    return elf


def symbols(elf):
    nm = find_tool(GCC_GLOBS).replace("gcc.exe", "nm.exe").replace("-gcc", "-nm")
    r = subprocess.run([nm, "-n", "-C", elf], capture_output=True, text=True)
    syms = []
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] in "TtWw":
            syms.append((int(parts[0], 16), parts[2]))
    data = {}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            data[parts[2]] = int(parts[0], 16)
    return syms, data


def func_at(syms, pc):
    best = None
    for a, n in syms:
        if a <= (pc & ~1):
            best = n
        else:
            break
    return best


HOOKS = r'''
m = self.Machine
def _t():
    return m.ElapsedVirtualTime.TimeElapsed.TotalMilliseconds
def _mk(port, pin):
    def h(s):
        print('PINEVT %.4f %s %d %d' % (_t(), port, pin, 1 if s else 0))
    return h
_ports = {}
for p in "PORTS":
    try:
        _ports[p] = m['sysbus.gpioPort' + p]
    except Exception:
        continue
    for pin in range(16):
        _ports[p].Connections[pin].AddStateChangedHook(_mk(p, pin))
def _mkuart(name):
    def h(c):
        print('UARTCHR %s %d' % (name, c))
    return h
for u in ['usart1', 'usart2', 'usart3', 'usart4', 'usart5', 'usart6', 'uart4', 'uart5']:
    try:
        m['sysbus.' + u].CharReceived += _mkuart(u)
    except Exception:
        pass
import sys as _sys
_sys.path.append(COMMON_DIR)
import clocksync
def check_clock():
    c = clocksync.sync(m, BOARD)
    if c:
        print('CLOCK %.4f %d' % (_t(), c[1]))
def final_report():
    print('FINALPC %d' % m['sysbus.cpu'].PC.RawValue)
    try:
        if MSG_ADDR:
            raw = bytearray(m.SystemBus.ReadBytes(MSG_ADDR, 160))
            if raw[0]:
                print('EMUMSG ' + ''.join('%02x' % x for x in raw))
        if OUT_ADDR:
            head = int(m.SystemBus.ReadDoubleWord(OUT_ADDR + 1024))
            raw = list(bytearray(m.SystemBus.ReadBytes(OUT_ADDR, 1024)))
            seq = raw[:head] if head <= 1024 else raw[head % 1024:] + raw[:head % 1024]
            print('EMUOUT ' + ''.join('%02x' % x for x in seq))
    except Exception as e:
        print('EMUERR %s' % e)
    for p, dev in _ports.items():
        for pin in range(16):
            print('PINSTATE %s %d %d' % (p, pin, 1 if dev.Connections[pin].IsSet else 0))
    for name, addr in REGS:
        print('REG %s %d' % (name, m.SystemBus.ReadDoubleWord(addr)))
    print('RUN_COMPLETE')
print('HOOKS_OK')
'''


class RenodeError(RuntimeError):
    def __init__(self, message, output=""):
        super().__init__(message)
        self.output = output


def renode_launch_options(run_dir):
    scratch = os.path.join(run_dir, "tmp")
    os.makedirs(scratch, exist_ok=True)
    env = dict(os.environ, TEMP=scratch, TMP=scratch, TMPDIR=scratch,
               DOTNET_BUNDLE_EXTRACT_BASE_DIR=scratch)
    config = os.path.join(run_dir, "renode.config")
    with open(config, "w", encoding="utf-8") as settings:
        settings.write(f"[general]\nhistory-path = {fw(os.path.join(run_dir, 'history'))}\n")
    return ["--config", config], env


def renode_path(path):
    return "@" + fw(os.path.abspath(path)).replace(" ", "\\ ")


def run_renode(board, elf, seconds, stimuli, gui, scc_addr, msg_addr=0, out_addr=0):
    renode = find_tool(RENODE_CANDIDATES)
    if not renode:
        raise RenodeError("Renode not found.")
    if gui:
        # The window outlives this process, so its files stay in the build folder.
        os.makedirs(BUILD, exist_ok=True)
        run_dir = tempfile.mkdtemp(prefix="renode-", dir=BUILD)
        return _run_renode(renode, run_dir, board, elf, seconds, stimuli, gui, msg_addr, out_addr)
    with tempfile.TemporaryDirectory(prefix="stm32-renode-") as run_dir:
        return _run_renode(renode, run_dir, board, elf, seconds, stimuli, gui, msg_addr, out_addr)


def _run_renode(renode, run_dir, board, elf, seconds, stimuli, gui, msg_addr, out_addr):
    b = BOARDS[board]
    options, env = renode_launch_options(run_dir)
    # platform with absolute script paths
    repl_src = Path(HERE, "boards", b["repl"]).read_text(encoding="utf-8")
    repl_src = re.sub(r'filename: "([^"/\\]+)"', lambda m_: f'filename: "{fw(os.path.join(HERE, "boards", m_.group(1)))}"', repl_src)
    repl = os.path.join(run_dir, "platform.repl")
    Path(repl).write_text(repl_src, encoding="utf-8")
    regs = [(f"RCC_EN", b["rcc_en"][0])]
    for p, base in GPIO_BASE[board].items():
        if board == "bluepill":
            regs += [(f"GPIO{p}_CRL", base), (f"GPIO{p}_CRH", base + 4)]
        else:
            regs += [(f"GPIO{p}_MODER", base)]
    hooks = (HOOKS.replace("PORTS", b["ports"]).replace("COMMON_DIR", repr(fw(os.path.join(HERE, "common"))))
             .replace("BOARD", repr(board))
             .replace("REGS", repr(regs)).replace("MSG_ADDR", str(msg_addr or 0)).replace("OUT_ADDR", str(out_addr or 0)))
    hooks_py = os.path.join(run_dir, "hooks.py")
    Path(hooks_py).write_text(hooks, encoding="utf-8")

    L = [f'mach create "{board}"',
         f"machine LoadPlatformDescription {renode_path(repl)}",
         f"nvic Frequency {b['reset_hz']}",
         f"cpu PerformanceInMips {b['reset_hz'] // 1_000_000}",
         f"sysbus LoadELF {renode_path(elf)}",
         "cpu VectorTableOffset 0x08000000"]
    if gui:
        L += ["logLevel -1 gpioPortC.UserLED", "showAnalyzer sysbus.usart1", "showAnalyzer sysbus.usart2", "start"]
    else:
        L += [f"include {renode_path(hooks_py)}"]
        cfgr = 0x40023808 if board == "blackpill" else 0x40021004
        hook = (f"import clocksync; c = clocksync.sync(cpu.GetMachine(), '{board}'); "
                "print('CLOCK %.4f %d' % (cpu.GetMachine().ElapsedVirtualTime.TimeElapsed.TotalMilliseconds, c[1])) if c else None")
        L += ['python "check_clock()"', f'sysbus AddWatchpointHook {cfgr:#x} DoubleWord Write "{hook}"']
        # stimulus initial levels (pull-ups) at t=0
        events = []
        for (port, pin), changes in stimuli.items():
            L.append(f"gpioPort{port} OnGPIO {pin} {'true' if changes[0][1] else 'false'}")
            events += [(t, port, pin, v) for t, v in changes[1:]]
        events.sort()
        t_now, step = 0.0, 0.05
        marks = sorted({round(t, 4) for t, *_ in events if 0 < t < seconds} | {seconds})
        for mark in marks:
            while t_now < mark - 1e-9:
                dt = min(step, mark - t_now)
                L += [f'emulation RunFor "{dt:.4f}"', 'python "check_clock()"']
                t_now += dt
            for t, port, pin, v in events:
                if abs(t - mark) < 1e-9:
                    L.append(f"gpioPort{port} OnGPIO {pin} {'true' if v else 'false'}")
        L += ['python "final_report()"', "quit"]
    resc = os.path.join(run_dir, "run.resc")
    Path(resc).write_text("\n".join(L) + "\n", encoding="utf-8")
    launch = [renode, *options, "--execute", f"include {renode_path(resc)}"]
    if gui:
        print("== Opening Renode window (LED changes are printed in the log window). Close it to stop.")
        subprocess.Popen(launch, env=env)
        sys.exit(0)
    print(f"== Emulating {seconds} s of {b['title']} in Renode ...", file=sys.stderr)
    try:
        r = subprocess.run([*launch, "--disable-gui", "--plain", "--console"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                           env=env)
    except subprocess.TimeoutExpired as e:
        output = ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace")
        raise RenodeError("Renode timed out.", output) from e
    except OSError as e:
        raise RenodeError(f"Could not start Renode: {e}") from e
    output = r.stdout + r.stderr
    if r.returncode:
        raise RenodeError(f"Renode exited with code {r.returncode}.", output)
    lines = r.stdout.splitlines()
    if ("HOOKS_OK" not in lines or not any(re.fullmatch(r"FINALPC \d+", line) for line in lines)
            or "RUN_COMPLETE" not in lines
            or "There was an error executing command" in output):
        raise RenodeError("Renode did not complete the simulation.", output)
    return output


def parse_stimuli(board, presses, sets):
    st = {}
    for p in presses:
        m = re.fullmatch(r"(\w+)@([\d.]+)-([\d.]+)", p.strip())
        if not m:
            sys.exit(f"Bad --press '{p}' (use PA0@1.0-2.5)")
        port, pin = parse_pin(m.group(1))
        st.setdefault((port, pin), [(0.0, 1)])
        st[(port, pin)] += [(float(m.group(2)), 0), (float(m.group(3)), 1)]
    for s in sets:
        m = re.fullmatch(r"(\w+)=([01])@([\d.]+)", s.strip())
        if not m:
            sys.exit(f"Bad --set '{s}' (use PB3=1@0.5)")
        port, pin = parse_pin(m.group(1))
        lst = st.setdefault((port, pin), [(0.0, 1 - int(m.group(2)))])
        lst.append((float(m.group(3)), int(m.group(2))))
    for k in st:
        st[k].sort()
    if board == "blackpill" and ("A", 0) not in st:
        st[("A", 0)] = [(0.0, 1)]  # KEY released (pull-up)
    return st


def mode_of(board, regs, port, pin):
    if board == "bluepill":
        reg = regs.get(f"GPIO{port}_CRL" if pin < 8 else f"GPIO{port}_CRH", 0x44444444)
        nib = (reg >> ((pin % 8) * 4)) & 0xF
        if nib & 3:
            return "AF output" if nib & 8 else "output"
        return "input"
    reg = regs.get(f"GPIO{port}_MODER", 0)
    return {0: "input", 1: "output", 2: "alternate", 3: "analog"}[(reg >> (pin * 2)) & 3]


def analyse(board, out, seconds, stimuli, syms):
    b = BOARDS[board]
    ev, pinstate, regs, uart, clocks, pc = [], {}, {}, {}, [], None
    for line in out.splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "PINEVT":
            try:
                ev.append((float(p[1]), p[2], int(p[3]), int(p[4])))
            except (ValueError, IndexError):
                continue   # a Renode log line got mixed into the output
        elif p[0] == "PINSTATE":
            pinstate[(p[1], int(p[2]))] = int(p[3])
        elif p[0] == "REG":
            regs[p[1]] = int(p[2])
        elif p[0] == "UARTCHR":
            uart.setdefault(p[1], []).append(int(p[2]))
        elif p[0] == "CLOCK":
            clocks.append((float(p[1]), int(p[2])))
        elif p[0] == "FINALPC":
            pc = int(p[1])
    errors = [l for l in out.splitlines() if re.search(r"\[ERROR\]|Exception|E\d\d:", l)
              and "PINEVT" not in l]
    inputs = {k for k in stimuli}
    # build traces
    pins = {}
    for t, port, pin, v in ev:
        if (port, pin) in inputs:
            continue
        tr = pins.setdefault(f"P{port}{pin}", [])
        if not tr or tr[-1][1] != v:
            tr.append([round(t, 3), v])
    for (port, pin), changes in stimuli.items():
        pins[f"P{port}{pin}"] = [[round(t * 1000, 3), v] for t, v in changes]
    outputs = {}
    for (port, pin), lvl in pinstate.items():
        mode = mode_of(board, regs, port, pin)
        name = f"P{port}{pin}"
        if name in pins or mode in ("output", "AF output"):
            init = 1 if name == "PC13" else 0   # reset state: floating input (PC13 LED off)
            if name not in pins:
                pins[name] = [[0, lvl]]
            elif (port, pin) not in inputs:
                tr = pins[name]
                if tr[0][1] == init:
                    tr[0][0] = 0          # first write keeps the reset level: not a visible change
                elif tr[0][0] < 0.5:
                    tr[0][0] = 0
                else:
                    tr.insert(0, [0, init])
            outputs[name] = mode if (port, pin) not in inputs else "input (stimulus)"
    # PC13 always shown
    if "PC13" not in pins:
        pins["PC13"] = [[0, pinstate.get(("C", 13), 1)]]
        outputs["PC13"] = mode_of(board, regs, "C", 13)
    warnings = []
    rcc_addr, bits = b["rcc_en"]
    en = regs.get("RCC_EN", 0)
    for name in pins:
        port = name[1]
        if (port, int(name[2:])) in inputs:
            continue
        if port in bits and not (en >> bits[port]) & 1 and len(pins[name]) > 1:
            warnings.append(f"GPIO{port} clock is NOT enabled in RCC, but {name} changes in the emulator. "
                            f"On real hardware {name} would stay dead. Enable it "
                            f"({'RCC->APB2ENR |= RCC_APB2ENR_IOP' + port + 'EN' if board == 'bluepill' else 'RCC->AHB1ENR |= RCC_AHB1ENR_GPIO' + port + 'EN'}).")
    if outputs.get("PC13", "input") == "input" and len(pins["PC13"]) <= 1:
        warnings.append("PC13 (on-board LED) was never configured as an output, so the LED stays OFF.")
    fn = func_at(syms, pc) if pc is not None else None
    if fn in ("Default_Handler", "HardFault_Handler", "MemManage_Handler", "BusFault_Handler",
              "UsageFault_Handler", "Error_Handler", "NMI_Handler"):
        warnings.append(f"At the end the CPU was stuck in {fn}() - the program crashed, called Error_Handler, "
                        f"or an interrupt fired that has no handler function (check the IRQHandler name).")
    if not ev and not stimuli:
        warnings.append("No GPIO pin changed during the whole emulation.")
    return dict(pins=pins, modes=outputs, warnings=warnings, errors=errors[:15],
                uart={k: bytes(v).decode("latin-1") for k, v in uart.items()},
                clocks=clocks, final_func=fn, final_pc=pc, duration_ms=seconds * 1000)


def print_timeline(res):
    print("\n== Pin timeline (emulated time)")
    for name, tr in sorted(res["pins"].items()):
        mode = res["modes"].get(name, "")
        led = ("  <- on-board LED (active LOW)" if "output" in mode else "  <- on-board LED, not used (stays off)") if name == "PC13" else ""
        print(f"  {name:5s} [{mode}]{led}")
        shown = tr if len(tr) <= 12 else tr[:10] + [None] + tr[-2:]
        for item in shown:
            if item is None:
                print(f"        ... ({len(tr) - 12} more changes) ...")
                continue
            t, v = item
            extra = (" LED ON" if v == 0 else " LED OFF") if name == "PC13" and "output" in mode else ""
            print(f"        {t:10.1f} ms  -> {'HIGH' if v else 'LOW '}{extra}")
    if res["clocks"]:
        print("  Core clock: " + ", ".join(f"{c / 1e6:g} MHz @ {t:.0f} ms" for t, c in res["clocks"]))
    for u, txt in res["uart"].items():
        print(f"\n== {u} output:\n{txt}")
    if res["final_func"]:
        print(f"\n  CPU was in {res['final_func']}() when emulation stopped.")
    for w in res["warnings"]:
        print("  WARNING: " + w)
    for e in res["errors"]:
        print("  RENODE: " + e)


def write_html(data):
    tpl = open(os.path.join(HERE, "common", "report.html"), encoding="utf-8").read()
    path = os.path.join(BUILD, "result.html")
    open(path, "w", encoding="utf-8").write(tpl.replace("/*DATA*/null", json.dumps(data)))
    return path


def main():
    ap = argparse.ArgumentParser(description="Emulate STM32 Bluepill/Blackpill code in Renode")
    ap.add_argument("board", choices=BOARDS)
    ap.add_argument("source", nargs="+", help=".c file(s), an .elf, or a CubeIDE project folder")
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--press", action="append", default=[], help="hold pin LOW: PA0@1.0-2.5")
    ap.add_argument("--set", action="append", default=[], help="drive input: PB3=1@0.5")
    ap.add_argument("-D", dest="defs", action="append", default=[], help="extra #define")
    ap.add_argument("--gui", action="store_true", help="open live Renode window")
    ap.add_argument("--no-open", action="store_true", help="do not open result.html")
    a = ap.parse_args()

    srcs = [os.path.abspath(s) for s in a.source]
    if len(srcs) == 1 and os.path.isdir(srcs[0]):
        elfs = sorted(glob.glob(os.path.join(srcs[0], "Debug", "*.elf")) + glob.glob(os.path.join(srcs[0], "Release", "*.elf")),
                      key=os.path.getmtime)
        if not elfs:
            sys.exit("No Debug/*.elf in that project. Build it in STM32CubeIDE first (hammer icon).")
        elf = elfs[-1]
        print("== Using CubeIDE build:", elf)
    elif len(srcs) == 1 and srcs[0].lower().endswith(".elf"):
        elf = srcs[0]
    else:
        elf = build(a.board, srcs, a.defs)
    syms, allsyms = symbols(elf)
    stimuli = parse_stimuli(a.board, a.press, a.set)
    os.makedirs(BUILD, exist_ok=True)
    log_path = os.path.join(BUILD, "renode_log.txt")
    try:
        out = run_renode(a.board, elf, a.seconds, stimuli, a.gui, allsyms.get("SystemCoreClock"))
    except RenodeError as e:
        with open(log_path, "w", encoding="utf-8") as log:
            log.write(e.output)
        print(e.output[-3000:])
        sys.exit(f"== {e} Full log: {log_path}")
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(out)
    res = analyse(a.board, out, a.seconds, stimuli, syms)
    print_timeline(res)
    b = BOARDS[a.board]
    res.update(board=a.board, title=b["title"], led_color=b["led_color"], pcb=b["pcb"],
               source=", ".join(os.path.basename(s) for s in a.source), button=b["button"])
    path = write_html(res)
    print(f"\n== Report: {path}")
    if not a.no_open:
        webbrowser.open("file:///" + fw(path))


if __name__ == "__main__":
    main()
