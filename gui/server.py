"""
STM32 Simulator - paste CubeMX main.c, press Run, watch the Blackpill (STM32F401CCU6).
Runs Renode in the background and serves the GUI at http://127.0.0.1:8770

    python gui/server.py            (or double-click "START SIMULATOR.bat")
"""
import glob, json, os, queue, re, struct, subprocess, sys, tempfile, threading, time, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs

GUI_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(GUI_DIR)
sys.path.insert(0, ROOT)
import emu  # noqa: E402
from sim import analyze as A, cubegen as G  # noqa: E402
from sim.build import build as sim_build, find_gcc, tool, validate_source_files  # noqa: E402
from sim.explain import explain  # noqa: E402

PORT = int(os.environ.get("STM32SIM_PORT", "8770"))
OUT = os.path.join(ROOT, "build", "gui")
WORKSPACE = os.path.join(GUI_DIR, "workspace.json")
EXAMPLES = os.path.join(ROOT, "examples")
fw = emu.fw
BOARD = "blackpill"

STUCK_FUNCS = {"Default_Handler": "an interrupt fired that has no handler function (check the name of your IRQHandler / callback)",
               "Error_Handler": "Error_Handler() was called - a HAL function returned an error",
               "emu_fault_c": "the program crashed (HardFault)", "emu_rtos_assert": "a FreeRTOS check failed",
               "vApplicationStackOverflowHook": "a task overflowed its stack", "vApplicationMallocFailedHook": "FreeRTOS ran out of memory",
               "NMI_Handler": "NMI"}
GPIO_RESET_MODER = {"A": 0xA8000000, "B": 0x00000280}
AHB1_BIT = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "H": 7}
TIMERS = {"TIM1": (5, 0, 2, [24, 25, 26, 27]), "TIM2": (4, 0, 1, [28]), "TIM3": (4, 1, 1, [29]),
          "TIM4": (4, 2, 1, [30]), "TIM5": (4, 3, 1, [50]), "TIM9": (5, 16, 2, [24]),
          "TIM10": (5, 17, 2, [25]), "TIM11": (5, 18, 2, [26])}
OC_MODES = {0: "timing (no pin)", 1: "active on match", 2: "inactive on match", 3: "toggle", 4: "force low",
            5: "force high", 6: "PWM1", 7: "PWM2"}
AF_NAMES = {
    "A0": {1: "TIM2_CH1", 2: "TIM5_CH1"}, "A1": {1: "TIM2_CH2", 2: "TIM5_CH2"},
    "A2": {1: "TIM2_CH3", 2: "TIM5_CH3", 3: "TIM9_CH1", 7: "USART2_TX"}, "A3": {1: "TIM2_CH4", 2: "TIM5_CH4", 3: "TIM9_CH2", 7: "USART2_RX"},
    "A5": {1: "TIM2_CH1", 5: "SPI1_SCK"}, "A6": {2: "TIM3_CH1", 5: "SPI1_MISO"}, "A7": {2: "TIM3_CH2", 5: "SPI1_MOSI"},
    "A8": {1: "TIM1_CH1", 4: "I2C3_SCL"}, "A9": {1: "TIM1_CH2", 7: "USART1_TX"}, "A10": {1: "TIM1_CH3", 7: "USART1_RX"},
    "A11": {1: "TIM1_CH4", 8: "USART6_TX"}, "A12": {8: "USART6_RX"}, "A13": {0: "SWDIO"}, "A14": {0: "SWCLK"},
    "A15": {1: "TIM2_CH1"}, "B0": {2: "TIM3_CH3"}, "B1": {2: "TIM3_CH4"}, "B3": {1: "TIM2_CH2"},
    "B4": {2: "TIM3_CH1"}, "B5": {2: "TIM3_CH2"}, "B6": {2: "TIM4_CH1", 4: "I2C1_SCL", 7: "USART1_TX"},
    "B7": {2: "TIM4_CH2", 4: "I2C1_SDA", 7: "USART1_RX"}, "B8": {2: "TIM4_CH3", 3: "TIM10_CH1", 4: "I2C1_SCL"},
    "B9": {2: "TIM4_CH4", 3: "TIM11_CH1", 4: "I2C1_SDA"}, "B10": {1: "TIM2_CH3", 4: "I2C2_SCL"},
}
FREE_PINS = ["PA5", "PA6", "PA7", "PB0", "PB1", "PB12", "PB13", "PB14", "PB15", "PA8", "PB5", "PB6", "PB7", "PB8", "PB9"]


def guess_labels(missing, current, used_pins):
    """Default pin for CubeMX labels when main.h is not pasted."""
    out, taken = {}, set(used_pins) | set(current.values())
    for lab in missing:
        if lab in current:
            out[lab] = current[lab]; continue
        up = lab.upper()
        cand = None
        if re.search(r"LED|LAMP|DIODA", up) and "PC13" not in taken:
            cand = "PC13"
        elif re.search(r"BTN|BUTTON|KEY|SW|TAST", up) and "PA0" not in taken:
            cand = "PA0"
        m = re.search(r"P([A-H])(\d{1,2})$", up)
        if m:
            cand = f"P{m.group(1)}{int(m.group(2))}"
        cand = cand or next(p for p in FREE_PINS + [f"PA{i}" for i in range(16)] if p not in taken)
        out[lab] = cand; taken.add(cand)
    return out


def load_workspace():
    try:
        w = json.load(open(WORKSPACE, encoding="utf-8"))
        if w.get("files"):
            return w
    except Exception:
        pass
    ex = os.path.join(EXAMPLES, "ex07_rtos_two_tasks.c")
    text = open(ex, encoding="utf-8").read() if os.path.exists(ex) else "/* paste your main.c here */\n"
    return {"files": {"main.c": text}, "labels": {}, "active": "main.c", "speed": 1.0}


def save_workspace(w):
    try:
        json.dump(w, open(WORKSPACE, "w", encoding="utf-8"), indent=1)
    except Exception:
        pass


def setup_status():
    gcc = find_gcc()
    renode = emu.find_tool(emu.RENODE_CANDIDATES)
    return {"python": sys.version.split()[0], "gcc": gcc, "renode": renode,
            "vendor": os.path.isdir(os.path.join(ROOT, "vendor", "STM32F4xx_HAL_Driver")),
            "ok": bool(gcc and renode)}


class Session:
    def __init__(self):
        self.lock = threading.RLock()
        self.lifecycle = threading.Lock()
        self.builder = None
        self.out_dir = OUT
        self.ws = load_workspace()
        self.proc = None
        self.gen = 0
        self.snap_evt = threading.Event()
        self.cmdq = queue.Queue()
        self.build_res = None
        self.elf = None
        self.reset_runtime()
        self.status, self.message = "idle", "Paste your main.c and press Run (Ctrl+Enter)."
        threading.Thread(target=self._loop, daemon=True).start()

    def reset_runtime(self):
        self.ready = False
        self.running = True
        self.t = 0.0
        self.pc = self.lr = 0
        self.pc_info = self.lr_info = None
        self.pins, self.gpio, self.rcc, self.tim, self.nvic, self.clocks = {}, {}, [0] * 6, {}, [0, 0, 0], []
        self.edges, self.edge_seq = [], 0
        self.uart = {}
        self.console, self.con_head = "", 0
        self.emu_msg = ""
        self.tasks, self.task_cur = [], -1
        self.log = []
        self.driven, self.override = {}, {}
        self.syms, self.funcs, self.a2l = {}, [], {}

    def add_log(self, s):
        self.log.append(s)
        del self.log[:-200]

    # ---------------- build + start ----------------
    def run(self, files, labels):
        with self.lifecycle:
            if self.builder and self.builder.is_alive():
                return False
            self.stop_renode()
            with self.lock:
                self.ws["files"], self.ws["labels"] = files, labels
                save_workspace(self.ws)
                self.reset_runtime()
                self.status, self.message = "building", "Building ..."
                self.build_res = self.elf = None
            self.builder = threading.Thread(target=self._build_and_start, args=(files, labels), daemon=True)
            self.builder.start()
            return True

    def _build_progress(self, message):
        with self.lock:
            if self.status == "building":
                self.message = message

    def _build_and_start(self, files, labels):
        try:
            an = A.analyze(files, labels)
            if an["labels_missing"]:
                labels = guess_labels(an["labels_missing"], labels, ["P" + k for k in an["pins"]])
                with self.lock:
                    self.ws["labels"] = labels
            res = sim_build(files, labels, progress=self._build_progress, out_dir=self.out_dir)
        except Exception as e:
            import traceback
            with self.lock:
                if self.status == "building":
                    self.status, self.message = "error", f"Internal build error: {e}"
                self.add_log(traceback.format_exc())
            return
        with self.lifecycle:
            with self.lock:
                if self.status != "building":
                    return
                self.build_res = res
                if not res["ok"]:
                    n = sum(1 for d in res["diags"] if d["sev"] == "error")
                    self.status, self.message = "error", f"Build failed: {n} error(s). See Problems below the code."
                    return
                self.elf = res["elf"]
            self.start_renode()

    def restart(self):
        with self.lifecycle:
            if self.elf and os.path.exists(self.elf):
                self.stop_renode()
                self.start_renode()

    def start_renode(self):
        b = emu.BOARDS[BOARD]
        renode = emu.find_tool(emu.RENODE_CANDIDATES)
        if not renode:
            self.status, self.message = "error", "Renode is not installed - see the Setup tab."
            return
        with self.lock:
            self.reset_runtime()
            self.status, self.message = "starting", "Starting the emulator ..."
        os.makedirs(self.out_dir, exist_ok=True)
        # symbols
        nm = subprocess.run([tool(find_gcc(), "nm"), "-n", self.elf], capture_output=True, text=True).stdout
        for line in nm.splitlines():
            p = line.split()
            if len(p) == 3:
                self.syms[p[2]] = int(p[0], 16)
                if p[1] in "TtWw":
                    self.funcs.append((int(p[0], 16), p[2]))
        mem = []
        for name, size in (("emu_msg", 160), ("emu_console", 1028), ("emu_tasks", 16 * 36), ("emu_task_count", 4), ("emu_task_cur", 4)):
            if name in self.syms:
                mem.append((name, self.syms[name], size))
        repl_src = open(os.path.join(ROOT, "boards", b["repl"])).read()
        repl_src = re.sub(r"UserButton:.*?-> gpioPortA@0\n", "", repl_src, flags=re.S)
        repl = os.path.join(self.out_dir, "platform.repl")
        open(repl, "w").write(repl_src)
        hooks = (open(os.path.join(ROOT, "common", "live_hooks.py")).read()
                 .replace("COMMON_DIR", repr(fw(os.path.join(ROOT, "common"))))
                 .replace("BOARD_NAME", repr(BOARD)).replace("PORTS", repr(b["ports"])).replace("MEM_LIST", repr(mem)))
        hooks_py = os.path.join(self.out_dir, "hooks.py")
        open(hooks_py, "w").write(hooks)
        hook = "import clocksync; clocksync.sync(cpu.GetMachine(), 'blackpill')"
        cmds = ['emulation SetGlobalQuantum "0.0001"', f'mach create "{BOARD}"',
                f"machine LoadPlatformDescription {emu.renode_path(repl)}", f"sysbus LoadELF {emu.renode_path(self.elf)}",
                "cpu VectorTableOffset 0x08000000", f"include {emu.renode_path(hooks_py)}",
                f'sysbus AddWatchpointHook 0x40023808 DoubleWord Write "{hook}"', 'python "snap()"']
        try:
            options, env = emu.renode_launch_options(self.out_dir)
            with self.lock:
                self.gen += 1
                gen = self.gen
                self.proc = subprocess.Popen([renode, *options, "--disable-gui", "--plain", "--console"],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            with self.lock:
                self.status, self.message = "error", f"Could not start Renode: {e}"
            return
        threading.Thread(target=self._reader, args=(self.proc, gen), daemon=True).start()
        for c in cmds:
            self.send(c)

    def stop_renode(self):
        with self.lock:
            p, self.proc = self.proc, None
            self.ready = False
            self.gen += 1
        if p:
            try:
                p.stdin.write("quit\n"); p.stdin.flush()
            except Exception:
                pass
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

    def stop(self):
        with self.lifecycle:
            self.stop_renode()
            with self.lock:
                self.status, self.message = "stopped", "Stopped. Press Run to start again."

    def send(self, cmd):
        p = self.proc
        if p and p.poll() is None:
            try:
                p.stdin.write(cmd + "\n"); p.stdin.flush()
            except Exception:
                pass

    def _reader(self, proc, gen):
        grab = 0
        for line in proc.stdout:
            if gen != self.gen:
                break
            line = line.rstrip("\n")
            if line.startswith("SNAP "):
                try:
                    self.on_snap(json.loads(line[5:]))
                except Exception as e:
                    self.add_log(f"snapshot error: {e}")
                self.snap_evt.set()
            elif "[ERROR]" in line or "There was an error" in line or "Exception" in line:
                self.add_log(re.sub(r"^\[[\d:.]+\] ", "", line)[:300]); grab = 2
            elif grab and line.strip() and not line.startswith("("):
                self.add_log("    " + line[:300]); grab -= 1
        if gen == self.gen:
            with self.lock:
                self.ready = False
                self.status, self.message = "error", "The emulator stopped unexpectedly - press Run again."
            self.snap_evt.set()

    def _loop(self):
        frame = 0.05
        while True:
            if not (self.proc and self.ready):
                time.sleep(0.05); continue
            while not self.cmdq.empty():
                self.send(self.cmdq.get())
            t0 = time.time()
            speed = float(self.ws.get("speed", 1.0))
            self.snap_evt.clear()
            if self.running:
                virt = min(frame * speed, 0.5) if speed > 0 else 0.25
                self.send(f'emulation RunFor "{virt:.6f}"')
            self.send('python "snap()"')
            self.snap_evt.wait(60)
            spent = time.time() - t0
            if self.running and speed > 0:
                time.sleep(max(0.0, frame - spent))
            else:
                time.sleep(0.03 if self.running else 0.15)

    # ---------------- decoding ----------------
    def addr2line(self, addr):
        if not addr:
            return None
        addr &= ~1
        if addr in self.a2l:
            return self.a2l[addr]
        info = None
        try:
            out = subprocess.run([tool(find_gcc(), "addr2line"), "-f", "-e", self.elf, hex(addr)],
                                 capture_output=True, text=True, timeout=5).stdout.split("\n")
            func = out[0].strip()
            fl = out[1].strip() if len(out) > 1 else ""
            m = re.match(r"(.*):(\d+)", fl)
            info = {"func": func, "file": os.path.basename(m.group(1)) if m else None,
                    "line": int(m.group(2)) if m and m.group(2) != "0" else None}
        except Exception:
            pass
        self.a2l[addr] = info
        return info

    def on_snap(self, s):
        with self.lock:
            if not self.ready:
                self.ready = True
                self.status, self.message = "running", ""
            self.t = s["t"]
            self.pc, self.lr = s["pc"], s.get("lr", 0)
            self.gpio, self.rcc, self.tim, self.nvic = s["gpio"], s["rcc"], s["tim"], s["nvic"]
            self.clocks = s.get("clocks") or self.clocks
            for k, v in s["pins"].items():
                self.pins[k] = v
            for key, t, v in s["edges"]:
                self.edge_seq += 1
                self.edges.append((self.edge_seq, key, t, v))
            if len(self.edges) > 60000:
                del self.edges[:-40000]
            for u, chars in s["uart"].items():
                self.uart[u] = (self.uart.get(u, "") + bytes(chars).decode("latin-1"))[-20000:]
            mem = {k: bytes.fromhex(v) for k, v in s.get("mem", {}).items()}
            if "emu_msg" in mem:
                self.emu_msg = mem["emu_msg"].split(b"\0", 1)[0].decode("utf-8", "replace")
            if "emu_console" in mem:
                buf, head = mem["emu_console"][:1024], struct.unpack("<I", mem["emu_console"][1024:1028])[0]
                new = head - self.con_head
                if new > 0:
                    if new > 1024:
                        new = 1024
                    data = bytes(buf[(head - new + i) % 1024] for i in range(new))
                    self.console = (self.console + data.decode("latin-1"))[-20000:]
                self.con_head = head
            if "emu_tasks" in mem and "emu_task_count" in mem:
                n = min(struct.unpack("<I", mem["emu_task_count"])[0], 16)
                cur = struct.unpack("<I", mem.get("emu_task_cur", b"\xff\xff\xff\xff"))[0]
                tasks = []
                for i in range(n):
                    rec = mem["emu_tasks"][i * 36:(i + 1) * 36]
                    name = rec[:16].split(b"\0", 1)[0].decode("utf-8", "replace")
                    handle, prio, sw, ticks, last = struct.unpack("<5I", rec[16:36])
                    tasks.append({"name": name, "prio": prio, "switches": sw, "ticks": ticks, "last": last, "running": i == cur})
                self.tasks = tasks
            # inputs follow pull-up / pull-down unless the user set them
            for port, regs in self.gpio.items():
                moder, pupdr = regs[0], regs[2]
                for n in range(16):
                    key = f"{port}{n}"
                    if (moder >> (2 * n)) & 3 != 0:
                        continue
                    want = self.override.get(key)
                    if want is None:
                        want = 1 if ((pupdr >> (2 * n)) & 3) == 1 else 0
                    if self.driven.get(key) != want:
                        self.driven[key] = want
                        self.cmdq.put(f"gpioPort{port} OnGPIO {n} {'true' if want else 'false'}")

    def func_at(self, addr):
        best = None
        for a, n in self.funcs:
            if a <= (addr & ~1):
                best = n
            else:
                break
        return best

    def state(self, since):
        with self.lock:
            pins = {}
            for port, regs in self.gpio.items():
                moder, otyper, pupdr, idr, odr, afrl, afrh = regs
                for n in range(16):
                    key = f"{port}{n}"
                    mode = (moder >> (2 * n)) & 3
                    af = ((afrl >> (4 * n)) if n < 8 else (afrh >> (4 * (n - 8)))) & 0xF
                    lv = self.pins.get(key, [0, 0, 0])
                    level = lv[0] if mode else self.driven.get(key, (idr >> n) & 1)
                    pins[key] = {"mode": ["input", "output", "alternate", "analog"][mode],
                                 "pull": ["none", "up", "down", "?"][(pupdr >> (2 * n)) & 3], "od": (otyper >> n) & 1,
                                 "level": level, "duty": lv[1] if mode in (1, 2) else level, "toggles": lv[2],
                                 "af": af if mode == 2 else None, "afname": AF_NAMES.get(key, {}).get(af) if mode == 2 else None,
                                 "override": self.override.get(key)}
            c = self.clocks or [16000000] * 6
            timers = []
            for name, (ri, bit, bus, irqs) in TIMERS.items():
                r = self.tim.get(name)
                if not r:
                    continue
                cr1, dier, sr, ccmr1, ccmr2, ccer, cnt, psc, arr, *ccr = r
                clk = c[4] if bus == 1 else c[5]
                chans = []
                for i in range(4):
                    ccm = (ccmr1 if i < 2 else ccmr2) >> (8 * (i % 2))
                    sel, ocm, on = ccm & 3, (ccm >> 4) & 7, (ccer >> (4 * i)) & 1
                    if on or ocm or sel:
                        chans.append({"ch": i + 1, "mode": "input capture" if sel else OC_MODES[ocm], "enabled": bool(on), "ccr": ccr[i],
                                      "duty": round(min(ccr[i], arr + 1) / (arr + 1) * 100, 1) if arr else 0})
                timers.append({"name": name, "clock_on": bool((self.rcc[ri] >> bit) & 1), "running": bool(cr1 & 1), "psc": psc,
                               "arr": arr, "cnt": cnt, "tick_hz": clk / (psc + 1), "update_hz": clk / (psc + 1) / (arr + 1) if arr else 0,
                               "uie": bool(dier & 1), "nvic": any((self.nvic[q // 32] >> (q % 32)) & 1 for q in irqs),
                               "chans": chans, "timclk": clk, "timebase": name == f"TIM{(self.build_res or {}).get('analysis', {}).get('timebase')}"})
            warnings = []
            ahb1 = self.rcc[3] if len(self.rcc) > 3 else 0
            for port, regs in self.gpio.items():
                if regs[0] != GPIO_RESET_MODER.get(port, 0) and not (ahb1 >> AHB1_BIT[port]) & 1:
                    warnings.append({"sev": "error", "msg": f"GPIO{port} is configured but its clock is OFF. On a real board these pins would not work.",
                                     "hint": f"Add __HAL_RCC_GPIO{port}_CLK_ENABLE(); before HAL_GPIO_Init(GPIO{port}, ...)."})
            for tm in timers:
                if tm["running"] and not tm["clock_on"]:
                    warnings.append({"sev": "error", "msg": f"{tm['name']} runs here but its RCC clock is OFF - a real chip would ignore it.",
                                     "hint": f"__HAL_RCC_{tm['name']}_CLK_ENABLE();"})
                if tm["uie"] and tm["running"] and not tm["nvic"]:
                    warnings.append({"sev": "warn", "msg": f"{tm['name']} interrupt is enabled in the timer but not in the NVIC, so the callback never runs.",
                                     "hint": f"HAL_NVIC_EnableIRQ(...) for {tm['name']} (CubeMX: NVIC Settings tab of the timer)."})
            func = self.func_at(self.pc) if self.funcs else None
            stuck = None
            if func in STUCK_FUNCS and self.ready:
                where = None
                if func == "Error_Handler":
                    where = self.addr2line(self.lr - 1 if self.lr else 0)
                elif func == "emu_fault_c":
                    m = re.search(r"PC=0x([0-9A-F]+)", self.emu_msg)
                    where = self.addr2line(int(m.group(1), 16)) if m else None
                cur = next((t["name"] for t in self.tasks if t["running"]), None)
                msg, rfunc = explain(self.emu_msg, cur)
                why = STUCK_FUNCS[func]
                if rfunc:
                    why, msg = msg, ""
                stuck = {"func": func, "why": why, "msg": msg, "where": where}
            edges = [e for e in self.edges if e[0] > since][-20000:]
            br = self.build_res
            return {"status": self.status, "message": self.message, "ready": self.ready, "running": self.running,
                    "t": self.t, "func": func, "pins": pins, "timers": timers, "stuck": stuck,
                    "clocks": {"sysclk": c[0], "hclk": c[1], "pclk1": c[2], "pclk2": c[3], "tim_apb1": c[4], "tim_apb2": c[5]},
                    "edges": edges, "seq": self.edge_seq, "uart": self.uart, "console": self.console, "tasks": self.tasks,
                    "warnings": warnings, "log": self.log[-40:], "gen": self.gen, "speed": self.ws.get("speed", 1.0),
                    "build": None if not br else {"ok": br["ok"], "diags": br["diags"], "notes": br["notes"],
                                                  "issues": br["analysis"]["issues"], "generated": sorted(br["generated"]),
                                                  "labels": self.ws.get("labels", {}), "rtos": br["analysis"]["rtos"]}}

    def set_input(self, pin, level):
        with self.lock:
            if level is None:
                self.override.pop(pin, None)
            else:
                self.override[pin] = int(level)
            port, n = pin[0], int(pin[1:])
            regs = self.gpio.get(port)
            if regs and (regs[0] >> (2 * n)) & 3 == 0:
                want = self.override.get(pin)
                if want is None:
                    want = 1 if ((regs[2] >> (2 * n)) & 3) == 1 else 0
                if self.driven.get(pin) != want:
                    self.driven[pin] = want
                    self.cmdq.put(f"gpioPort{port} OnGPIO {n} {'true' if want else 'false'}")


S = Session()


def analyze_only(files, labels):
    an = A.analyze(files, labels)
    if an["labels_missing"]:
        labels = guess_labels(an["labels_missing"], labels, ["P" + k for k in an["pins"]])
        an = A.analyze(files, labels)
    gen, notes, _ = G.generate(files, an)
    return {"analysis": an, "labels": labels, "notes": notes,
            "generated": {k: v for k, v in gen.items() if k not in ("startup_stm32f401_sim.c",)}}


def examples():
    out = []
    for f in sorted(glob.glob(os.path.join(EXAMPLES, "*.c"))):
        with open(f, encoding="utf-8", errors="replace") as source:
            head = source.read(400)
        m = re.match(r"\s*/\*\s*EXAMPLE:\s*(.*?)\s*\*/", head, re.S)
        if m:
            title = re.sub(r";?\s*try:.*$", "", m.group(1))
            out.append({"file": os.path.basename(f), "title": " ".join(title.split())})
    return out


def open_dialog(kind):
    res = {}
    def run():
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
        start = os.path.expanduser(r"~\STM32CubeIDE")
        if kind == "project":
            d = filedialog.askdirectory(title="Pick your STM32CubeIDE project folder", initialdir=start if os.path.isdir(start) else None)
            res["files"] = project_files(d) if d else {}
            res["name"] = os.path.basename(d) if d else ""
        else:
            fs = filedialog.askopenfilenames(title="Open main.c (and other .c/.h files)", initialdir=start if os.path.isdir(start) else None,
                                             filetypes=[("C files", "*.c *.h"), ("All", "*.*")])
            res["files"] = {os.path.basename(f): open(f, encoding="utf-8", errors="replace").read() for f in fs}
        root.destroy()
    t = threading.Thread(target=run); t.start(); t.join()
    return res


SKIP = re.compile(r"^(syscalls|sysmem|system_stm32\w+|startup_\w+|stm32f4xx_hal_conf)\.(c|h|s)$", re.I)


def project_files(d):
    """CubeIDE project: Core/Src/*.c + Core/Inc/*.h (CubeMX's own it.c / msp.c / main.h are used as they are)."""
    files = {}
    for sub, pat in (("Core/Src", "*.c"), ("Core/Inc", "*.h"), ("Src", "*.c"), ("Inc", "*.h")):
        for f in glob.glob(os.path.join(d, sub, pat)):
            name = os.path.basename(f)
            if not SKIP.match(name):
                files[name] = open(f, encoding="utf-8", errors="replace").read()
    return files


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _local_origin(self):
        port = self.server.server_address[1]
        suffix = f":{port}" if port != 80 else ""
        hosts = self.headers.get_all("Host", [])
        if len(hosts) == 1 and hosts[0] in ("127.0.0.1" + suffix, "localhost" + suffix):
            return "http://" + hosts[0]
        return None

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._local_origin():
            return self._json({"error": "Use the simulator's local address."}, 403)
        p = self.path
        if p in ("/", "/index.html"):
            b = open(os.path.join(GUI_DIR, "index.html"), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif p == "/api/completions":
            from sim.completions import build as comp_build
            self._json(comp_build())
        elif p == "/api/projdefault":
            try:
                from sim import projgen
                self._json(projgen.default_config())
            except Exception as e:
                self._json({"error": str(e)})
        elif p == "/api/tutorial":
            b = open(os.path.join(ROOT, "TUTORIAL.md"), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif p in ("/studio.css", "/studio.js", "/scope.js", "/circuit.js", "/configurator.js", "/tutorial.js", "/tutorial_widgets.js"):
            b = open(os.path.join(GUI_DIR, p[1:]), "rb").read()
            self.send_response(200)
            mime = "text/css" if p.endswith(".css") else "text/javascript"
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif p.startswith("/api/state"):
            m = re.search(r"since=(\d+)", p)
            self._json(S.state(int(m.group(1)) if m else 0))
        elif p == "/api/workspace":
            self._json(S.ws)
        elif p == "/api/examples":
            self._json(examples())
        elif p.startswith("/api/example?"):
            name = parse_qs(p.split("?", 1)[1]).get("name", [""])[0]
            tutorial = re.fullmatch(r"tutorial/[\w-]+\.c", name)
            if tutorial or any(e["file"] == name for e in examples()):
                f = os.path.join(EXAMPLES, name)
                if os.path.isfile(f):
                    with open(f, encoding="utf-8") as source:
                        return self._json({"text": source.read()})
            self._json({"text": ""}, 404)
        elif p == "/api/setup":
            self._json(setup_status())
        elif p == "/api/generated":
            br = S.build_res
            self._json(br["generated"] if br else {})
        else:
            self.send_error(404)

    def do_POST(self):
        origin = self._local_origin()
        if not origin or self.headers.get_all("Origin", []) != [origin]:
            return self._json({"error": "Requests must come from the simulator window."}, 403)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Expected application/json."}, 415)
        p = self.path
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n <= 0:
                raise ValueError("Expected a JSON request body.")
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            if p in ("/api/run", "/api/save", "/api/analyze", "/api/projgen") and "files" in body:
                validate_source_files(body["files"])
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        if p == "/api/analyze":
            try:
                return self._json(analyze_only(body.get("files", {}), body.get("labels", {})))
            except Exception as e:
                return self._json({"error": str(e)})
        if p == "/api/projgen":
            try:
                import importlib
                from sim import projgen
                importlib.reload(projgen)
                old = body.get("files") if body.get("keep_user_code") else None
                res = projgen.generate(body.get("config", {}), old)
                if not res.get("errors") or body.get("force"):
                    S.ws["project"] = body.get("config", {}); save_workspace(S.ws)
                return self._json(res)
            except Exception as e:
                import traceback
                return self._json({"files": {}, "notes": [], "errors": [f"Generator error: {e}"], "trace": traceback.format_exc()})
        if p == "/api/run":
            if not S.run(body.get("files", {}), body.get("labels", {})):
                return self._json({"error": "A build is already in progress."}, 409)
        elif p == "/api/save":
            S.ws.update({k: body[k] for k in ("files", "labels", "active", "circuit", "project") if k in body}); save_workspace(S.ws)
        elif p == "/api/pause":
            S.running = False
        elif p == "/api/resume":
            S.running = True
        elif p == "/api/restart":
            S.restart()
        elif p == "/api/stop":
            S.stop()
        elif p == "/api/speed":
            S.ws["speed"] = float(body.get("speed", 1)); save_workspace(S.ws)
        elif p == "/api/input":
            S.set_input(body["pin"], body.get("level"))
        elif p == "/api/uart":
            uart, text = body.get("uart", "usart2"), body.get("text", "")
            if uart not in ("usart1", "usart2", "usart6") or not isinstance(text, str):
                return self._json({"error": "Invalid UART or text."}, 400)
            for ch in text.encode("latin-1", "replace"):
                S.cmdq.put(f"sysbus.{uart} WriteChar {ch}")
        elif p == "/api/open":
            return self._json(open_dialog(body.get("kind", "file")))
        elif p == "/api/quit":
            self._json({"ok": True})
            self.server.shutdown()
            return
        else:
            return self.send_error(404)
        self._json({"ok": True})


def open_window(url):
    for exe in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"]:
        if os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1600,1000",
                              f"--user-data-dir={os.path.join(ROOT, 'build', 'browser-profile')}"])
            return
    webbrowser.open(url)


def main():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print(f"The simulator already seems to be running - opening it at http://127.0.0.1:{PORT}/")
        open_window(f"http://127.0.0.1:{PORT}/")
        return
    url = f"http://127.0.0.1:{PORT}/"
    st = setup_status()
    print(f"STM32 Simulator running at {url}  (close this window to stop it)")
    print(f"  compiler: {st['gcc'] or 'NOT FOUND'}\n  renode:   {st['renode'] or 'NOT FOUND'}")
    if "--no-window" not in sys.argv:
        threading.Timer(0.6, open_window, args=(url,)).start()
    with srv, tempfile.TemporaryDirectory(prefix="stm32-gui-") as out_dir:
        S.out_dir = out_dir
        try:
            srv.serve_forever()
        finally:
            S.stop()
            if S.builder:
                S.builder.join()


if __name__ == "__main__":
    main()
