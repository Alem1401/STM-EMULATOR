"""
Project configurator back end ("Device Configuration Tool" of the simulator).

Turns the configuration the GUI collects (pins, clock, timers, UART, FreeRTOS) into the files
STM32CubeMX (STM32CubeIDE 1.17, HAL F4) generates for an STM32F401CCU6 (Blackpill):

    main.c, main.h, stm32f4xx_hal_msp.c

stm32f4xx_it.c, the TIM10 HAL time base (FreeRTOS projects) and FreeRTOSConfig.h are added by
sim/cubegen.py at build time, exactly as for a pasted CubeIDE project.

API
    generate(config, old_files=None) -> {"files": {name: text}, "notes": [str], "errors": [str]}
    default_config() -> dict
    merge_user_code(old_text, new_text) -> str
"""
import copy
import re

HSI_HZ = 16_000_000
HSE_HZ = 25_000_000          # Blackpill crystal

# UFQFPN48 pins in package order (CubeMX orders port clocks and GPIO blocks like this)
PACKAGE_PINS = (["PC13", "PC14", "PC15", "PH0", "PH1"] + [f"PA{i}" for i in range(8)] +
                ["PB0", "PB1", "PB2", "PB10", "PB12", "PB13", "PB14", "PB15"] +
                [f"PA{i}" for i in range(8, 16)] + [f"PB{i}" for i in range(3, 10)])
PIN_ORDER = {p: i for i, p in enumerate(PACKAGE_PINS)}

# timer -> channel -> possible pins (first one = CubeMX default), AF number
TIM_CH_PINS = {
    1: {1: ["PA8"], 2: ["PA9"], 3: ["PA10"], 4: ["PA11"]},
    2: {1: ["PA0", "PA5", "PA15"], 2: ["PA1", "PB3"], 3: ["PA2", "PB10"], 4: ["PA3"]},
    3: {1: ["PA6", "PB4"], 2: ["PA7", "PB5"], 3: ["PB0"], 4: ["PB1"]},
    4: {1: ["PB6"], 2: ["PB7"], 3: ["PB8"], 4: ["PB9"]},
    5: {1: ["PA0"], 2: ["PA1"], 3: ["PA2"], 4: ["PA3"]},
    9: {1: ["PA2"], 2: ["PA3"]},
    10: {1: ["PB8"]},
    11: {1: ["PB9"]},
}
TIM_AF = {1: 1, 2: 1, 3: 2, 4: 2, 5: 2, 9: 3, 10: 3, 11: 3}
APB2_TIMERS = {1, 9, 10, 11}
TIM_32BIT = {2, 5}
UART_PINS = {1: {"TX": ["PA9", "PB6"], "RX": ["PA10", "PB7"]},
             2: {"TX": ["PA2"], "RX": ["PA3"]},
             6: {"TX": ["PA11"], "RX": ["PA12"]}}
UART_AF = {1: 7, 2: 7, 6: 8}
APB2_UARTS = {1, 6}

# pin -> {function: AF number}
AF_TABLE = {}
for _t, _chs in TIM_CH_PINS.items():
    for _c, _ps in _chs.items():
        for _p in _ps:
            AF_TABLE.setdefault(_p, {})[f"TIM{_t}_CH{_c}"] = TIM_AF[_t]
for _u, _sig in UART_PINS.items():
    for _s, _ps in _sig.items():
        for _p in _ps:
            AF_TABLE.setdefault(_p, {})[f"USART{_u}_{_s}"] = UART_AF[_u]

PULL = {"none": "GPIO_NOPULL", "up": "GPIO_PULLUP", "down": "GPIO_PULLDOWN"}
SPEED = {"low": "GPIO_SPEED_FREQ_LOW", "medium": "GPIO_SPEED_FREQ_MEDIUM", "high": "GPIO_SPEED_FREQ_HIGH",
         "very_high": "GPIO_SPEED_FREQ_VERY_HIGH"}
EXTI_MODE = {"exti_rising": "GPIO_MODE_IT_RISING", "exti_falling": "GPIO_MODE_IT_FALLING",
             "exti_both": "GPIO_MODE_IT_RISING_FALLING"}
PIN_MODES = {"output", "input", "analog", "af"} | set(EXTI_MODE)
OC_MODES = {"pwm1": "TIM_OCMODE_PWM1", "pwm2": "TIM_OCMODE_PWM2", "timing": "TIM_OCMODE_TIMING",
            "toggle": "TIM_OCMODE_TOGGLE", "active": "TIM_OCMODE_ACTIVE", "inactive": "TIM_OCMODE_INACTIVE"}
AHB_DIVS = (1, 2, 4, 8, 16, 64, 128, 256, 512)
APB_DIVS = (1, 2, 4, 8, 16)
TIMEBASE_TIM = 10            # CubeMX: SYS > Timebase Source = TIM10 when FreeRTOS is used
TICK_PRIORITY = 15

COPYRIGHT = """  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */"""


def default_config():
    """What a fresh CubeMX project for the Blackpill looks like (HSI 16 MHz, Serial Wire debug)."""
    return {
        "name": "MyProject",
        "debug_swd": True,
        "clock": {"sysclk_source": "HSI", "pll_source": "HSI", "pllm": 16, "plln": 336, "pllp": 4, "pllq": 7,
                  "ahb": 1, "apb1": 1, "apb2": 1},
        "pins": {},
        "timers": {},
        "uarts": {},
        "freertos": {"enabled": False,
                     "tasks": [{"name": "defaultTask", "entry": "StartDefaultTask", "priority": "osPriorityNormal",
                                "stack": 128}],
                     "semaphores": [], "mutexes": [], "queues": []},
        "extras": {"start_calls": True},
    }


# ----------------------------------------------------------------------------------------------
# USER CODE merge (what CubeMX does when it regenerates a project)
# ----------------------------------------------------------------------------------------------
_SEC = re.compile(r"/\* USER CODE BEGIN ([^*\n]+?) \*/(.*?)/\* USER CODE END \1 \*/", re.S)
_KEPT = re.compile(r"/\* USER CODE kept from previous version \(section ([^)\n]+?) no longer exists\)(.*?)\*/", re.S)
_DEFAULT_BODIES = {re.sub(r"\s+", "", s) for s in (
    "", "/* add mutexes, ... */", "/* add semaphores, ... */", "/* start timers, add new ones, ... */",
    "/* add queues, ... */", "/* add threads, ... */", "/* add events, ... */",
    "/* Infinite loop */ for(;;) { osDelay(1); }",
    "/* User can add his own implementation to report the HAL error return state */ __disable_irq(); while (1) { }",
    "/* User can add his own implementation to report the file name and line number, ex: printf(\"Wrong parameters "
    "value: file %s on line %d\\r\\n\", file, line) */")}


def _escape_comment(s):
    return s.replace("/*", "/\\*").replace("*/", "*\\/")


def _unescape_comment(s):
    return s.replace("/\\*", "/*").replace("*\\/", "*/")


def _is_default_body(body):
    n = re.sub(r"\s+", "", body)
    if n in _DEFAULT_BODIES:
        return True
    # task header doc blocks
    return bool(re.fullmatch(r"/\*\*\*@briefFunctionimplementingthe\w+thread\.\*@paramargument:Notused\*@retvalNone\*/", n))


def _merge(old_text, new_text):
    """Returns (merged_text, [names of sections that were moved into a 'kept' comment block])."""
    live, kept = {}, {}
    for m in _SEC.finditer(old_text):
        live.setdefault(m.group(1), m.group(2))
    for m in _KEPT.finditer(old_text):             # blocks kept by an earlier regeneration
        kept.setdefault(m.group(1), _unescape_comment(m.group(2)))
    seen = set()

    def rep(m):
        name, body = m.group(1), m.group(2)
        seen.add(name)
        if name in live:
            body = live[name]
        elif name in kept and _is_default_body(body):
            body = kept.pop(name)                  # the section exists again: put the old code back
        return f"/* USER CODE BEGIN {name} */{body}/* USER CODE END {name} */"

    out = _SEC.sub(rep, new_text)
    lost = [(n, b) for n, b in live.items() if n not in seen and not _is_default_body(b)]
    lost += [(n, b) for n, b in kept.items() if n not in live and not (n in seen and _is_default_body(b))]
    if lost:
        out = out.rstrip("\n") + "\n"
        for n, b in lost:
            out += f"\n/* USER CODE kept from previous version (section {n} no longer exists){_escape_comment(b)}*/\n"
    return out, [n for n, _ in lost]


def merge_user_code(old_text, new_text):
    """Copy every USER CODE section of old_text into new_text (matched by section name).
    Sections that no longer exist are appended at the end inside a comment so nothing is lost."""
    return _merge(old_text, new_text)[0]


# ----------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------
def _pin_parts(p):
    return p[1], int(p[2:])


def _pin_sort(pins):
    return sorted(pins, key=lambda p: PIN_ORDER.get(p, 999))


def _ident(s):
    return isinstance(s, str) and re.fullmatch(r"[A-Za-z_]\w*", s) is not None


def _int(v, default):
    if v is None or v == "":
        return default
    try:
        return int(str(v).strip().lstrip("/"), 0)
    except (TypeError, ValueError):
        return None


def _bool(v, default):
    """GUI values may arrive as strings ("true", "0", "on")."""
    if v is None or v == "":
        return default
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _mhz(hz):
    return f"{hz / 1e6:g} MHz"


def _freq(hz):
    if hz >= 1e6:
        return f"{hz / 1e6:g} MHz"
    if hz >= 1e3:
        return f"{hz / 1e3:g} kHz"
    return f"{hz:g} Hz"


def _time(s):
    if s >= 1:
        return f"{s:g} s"
    if s >= 1e-3:
        return f"{s * 1e3:g} ms"
    return f"{s * 1e6:g} us"


def _if_error(call, ind="  "):
    return [f"{ind}if ({call} != HAL_OK)", f"{ind}{{", f"{ind}  Error_Handler();", f"{ind}}}"]


def _exti_irqn(n):
    return f"EXTI{n}_IRQn" if n <= 4 else ("EXTI9_5_IRQn" if n <= 9 else "EXTI15_10_IRQn")


class _Gen:
    def __init__(self, config):
        self.cfg = copy.deepcopy(config or {})
        self.notes, self.errors = [], []
        self.start_calls = []

    # ------------------------------------------------------------------ model
    def build_model(self):
        cfg = self.cfg
        fr = cfg.get("freertos") or {}
        self.rtos = _bool(fr.get("enabled"), False)
        self.def_prio = 5 if self.rtos else 0
        self.swd = _bool(cfg.get("debug_swd"), True)
        self._clock()
        self.labels = {}
        self.reserved = {}
        if self.swd:
            self.reserved.update({"PA13": "SYS_JTMS-SWDIO", "PA14": "SYS_JTCK-SWCLK"})
        if self.clk["hse_used"]:
            self.reserved.update({"PH0": "RCC_OSC_IN", "PH1": "RCC_OSC_OUT"})
        self._pins()
        self._timers()
        self._uarts()
        self._assign_af()
        self._rtos()
        self._check_exti()
        self._starts()

    def _clock(self):
        c = dict(default_config()["clock"])
        c.update({k: v for k, v in (self.cfg.get("clock") or {}).items() if v is not None})
        src = str(c.get("sysclk_source", "HSI")).upper()
        if src not in ("HSI", "HSE", "PLL"):
            self.errors.append(f"Clock: unknown SYSCLK source '{c.get('sysclk_source')}' (use HSI, HSE or PLL). Using HSI.")
            src = "HSI"
        psrc = str(c.get("pll_source", "HSI")).upper()
        if psrc not in ("HSI", "HSE"):
            self.errors.append(f"Clock: unknown PLL source '{c.get('pll_source')}' (use HSI or HSE). Using HSI.")
            psrc = "HSI"
        user_clock = self.cfg.get("clock") or {}
        m = _int(c.get("pllm"), 16)
        if "pllm" not in user_clock and psrc == "HSE":
            m = 25
        n, p, q = _int(c.get("plln"), 336), _int(c.get("pllp"), 4), _int(c.get("pllq"), 7)
        ahb, apb1, apb2 = _int(c.get("ahb"), 1), _int(c.get("apb1"), 1), _int(c.get("apb2"), 1)
        if ahb not in AHB_DIVS:
            self.errors.append(f"Clock: AHB prescaler /{c.get('ahb')} does not exist (use {', '.join(map(str, AHB_DIVS))}). Using /1.")
            ahb = 1
        for nm, v in (("APB1", apb1), ("APB2", apb2)):
            if v not in APB_DIVS:
                self.errors.append(f"Clock: {nm} prescaler /{v} does not exist (use 1, 2, 4, 8 or 16). Using /1.")
        apb1 = apb1 if apb1 in APB_DIVS else 1
        apb2 = apb2 if apb2 in APB_DIVS else 1
        pll_used = src == "PLL"
        if pll_used:
            bad = False
            if m is None or not 2 <= m <= 63:
                self.errors.append(f"Clock: PLLM = {c.get('pllm')} is invalid (2..63)."); bad = True
            if n is None or not 50 <= n <= 432:
                self.errors.append(f"Clock: PLLN = {c.get('plln')} is invalid (50..432)."); bad = True
            if p not in (2, 4, 6, 8):
                self.errors.append(f"Clock: PLLP = {c.get('pllp')} is invalid (2, 4, 6 or 8)."); bad = True
            if q is None or not 2 <= q <= 15:
                self.errors.append(f"Clock: PLLQ = {c.get('pllq')} is invalid (2..15)."); bad = True
            if bad:
                m, n, p, q = (m if m and 2 <= m <= 63 else 16), (n if n and 50 <= n <= 432 else 336), \
                    (p if p in (2, 4, 6, 8) else 4), (q if q and 2 <= q <= 15 else 7)
            base = HSE_HZ if psrc == "HSE" else HSI_HZ
            vin = base / m
            vco = vin * n
            sysclk = vco / p
            if not 0.95e6 <= vin <= 2.1e6:
                self.errors.append(f"Clock: PLL input = {psrc} {_mhz(base)} / M{m} = {_mhz(vin)}, but it must be "
                                   f"between 0.95 and 2.1 MHz (CubeMX recommends 2 MHz: M = {base // 2_000_000}).")
            if not 100e6 <= vco <= 432e6:
                self.errors.append(f"Clock: PLL VCO output = {_mhz(vin)} x N{n} = {_mhz(vco)}, but it must be "
                                   f"between 100 and 432 MHz.")
            usb = vco / q
        else:
            sysclk = HSE_HZ if src == "HSE" else HSI_HZ
            usb = None
        hclk = sysclk / ahb
        p1, p2 = hclk / apb1, hclk / apb2
        if sysclk > 84e6:
            self.errors.append(f"Clock: SYSCLK = {_mhz(sysclk)}, but the STM32F401 maximum is 84 MHz.")
        if hclk > 84e6:
            self.errors.append(f"Clock: HCLK = {_mhz(hclk)}, maximum is 84 MHz.")
        if p1 > 42e6:
            self.errors.append(f"Clock: APB1 = {_mhz(p1)}, but the maximum is 42 MHz - set the APB1 prescaler to /{2 if hclk <= 84e6 else 4}.")
        if p2 > 84e6:
            self.errors.append(f"Clock: APB2 = {_mhz(p2)}, maximum is 84 MHz.")
        latency = 0 if hclk <= 30e6 else (1 if hclk <= 60e6 else 2)
        self.clk = {"src": src, "pll_src": psrc, "pll_used": pll_used, "m": m, "n": n, "p": p, "q": q,
                    "ahb": ahb, "apb1": apb1, "apb2": apb2, "sysclk": sysclk, "hclk": hclk, "pclk1": p1, "pclk2": p2,
                    "tim1": p1 * (1 if apb1 == 1 else 2), "tim2": p2 * (1 if apb2 == 1 else 2), "latency": latency,
                    "hse_used": src == "HSE" or (pll_used and psrc == "HSE")}
        desc = {"HSI": "HSI 16 MHz (internal RC)", "HSE": "HSE 25 MHz crystal"}.get(src) or \
            f"PLL ({psrc} {_mhz(HSE_HZ if psrc == 'HSE' else HSI_HZ)} / M{m} x N{n} / P{p})"
        self.notes.append(f"Clock: SYSCLK = {_mhz(sysclk)} from {desc}, HCLK = {_mhz(hclk)}, APB1 = {_mhz(p1)} "
                          f"(timers {_mhz(self.clk['tim1'])}), APB2 = {_mhz(p2)} (timers {_mhz(self.clk['tim2'])}), "
                          f"FLASH_LATENCY_{latency}.")

    def _pins(self):
        self.gpio = {}      # pin -> settings (GPIO modes)
        self.af_req = {}    # function -> [pins] (explicit af pins)
        self.af_cfg = {}    # pin -> settings (af pins)
        labels_seen = {}
        for raw, s in (self.cfg.get("pins") or {}).items():
            pin = str(raw).strip().upper()
            s = dict(s or {})
            if pin not in PIN_ORDER:
                self.errors.append(f"{raw}: this pin does not exist on the STM32F401CCU6 (48-pin package).")
                continue
            if pin in self.reserved:
                why = "Serial Wire debug (SYS > Debug)" if pin in ("PA13", "PA14") else "the HSE crystal (RCC > HSE)"
                self.errors.append(f"{pin} is reserved for {why} - it can not be used as {s.get('mode', 'GPIO')}.")
                continue
            mode = str(s.get("mode", "output")).lower()
            if mode not in PIN_MODES:
                self.errors.append(f"{pin}: unknown mode '{s.get('mode')}'.")
                continue
            lab = s.get("label")
            if lab:
                lab = str(lab).strip()
                if not _ident(lab):
                    self.errors.append(f"{pin}: label '{lab}' is not a valid C name (letters, digits, _; no spaces).")
                    lab = None
                elif lab in labels_seen:
                    self.errors.append(f"Label '{lab}' is used for {labels_seen[lab]} and {pin} - labels must be unique.")
                    lab = None
                else:
                    labels_seen[lab] = pin
                    self.labels[pin] = lab
            pull = str(s.get("pull", "none")).lower()
            if pull not in PULL:
                self.errors.append(f"{pin}: unknown pull '{s.get('pull')}' (none, up, down).")
                pull = "none"
            otype = str(s.get("otype", "pp")).lower()
            if otype not in ("pp", "od"):
                self.errors.append(f"{pin}: unknown output type '{s.get('otype')}' (pp, od).")
                otype = "pp"
            speed = s.get("speed")
            if speed is not None and str(speed).lower() not in SPEED:
                self.errors.append(f"{pin}: unknown speed '{speed}' (low, medium, high, very_high).")
                speed = None
            d = {"mode": mode, "pull": pull, "otype": otype, "speed": str(speed).lower() if speed else None,
                 "level": 1 if _int(s.get("level"), 0) else 0, "priority": s.get("priority")}
            if mode == "af":
                fn = str(s.get("af") or "").strip().upper()
                if not fn:
                    self.errors.append(f"{pin}: mode 'af' needs an alternate function (e.g. TIM3_CH1 or USART2_TX).")
                    continue
                if fn not in AF_TABLE.get(pin, {}):
                    can = ", ".join(sorted(AF_TABLE.get(pin, {}))) or "no timer/USART function"
                    where = [p for p, fs in AF_TABLE.items() if fn in fs]
                    self.errors.append(f"{pin} can not be {fn} on the STM32F401CCU6 ({pin} offers: {can})."
                                       + (f" {fn} is available on {', '.join(_pin_sort(where))}." if where else
                                          " This function is not supported by the configurator."))
                    continue
                d["af"] = fn
                self.af_cfg[pin] = d
                self.af_req.setdefault(fn, []).append(pin)
            else:
                if mode in EXTI_MODE:
                    pr = _int(d["priority"], self.def_prio)
                    if pr is None or not 0 <= pr <= 15:
                        self.errors.append(f"{pin}: EXTI priority must be 0..15.")
                        pr = self.def_prio
                    d["priority"] = pr
                self.gpio[pin] = d

    def _timers(self):
        self.timers = []
        for raw, t in (self.cfg.get("timers") or {}).items():
            mm = re.fullmatch(r"TIM(\d+)", str(raw).strip().upper())
            n = int(mm.group(1)) if mm else None
            if n not in TIM_CH_PINS:
                self.errors.append(f"{raw}: the STM32F401 has TIM1-TIM5 and TIM9-TIM11 only.")
                continue
            t = dict(t or {})
            if self.rtos and n == TIMEBASE_TIM:
                self.errors.append(f"TIM{n} is the HAL time base when FreeRTOS is used (SYS > Timebase Source = TIM10) - "
                                   f"use another timer (e.g. TIM3 or TIM11).")
                continue
            mode = str(t.get("mode", "base")).lower()
            if mode not in ("base", "pwm", "oc"):
                self.errors.append(f"TIM{n}: unknown mode '{t.get('mode')}' (base, pwm, oc).")
                mode = "base"
            psc = _int(t.get("prescaler"), 0)
            per = _int(t.get("period"), 65535)
            maxper = 0xFFFFFFFF if n in TIM_32BIT else 0xFFFF
            if psc is None or not 0 <= psc <= 0xFFFF:
                self.errors.append(f"TIM{n}: Prescaler must be 0..65535.")
                psc = 0
            if per is None or not 0 < per <= maxper:
                self.errors.append(f"TIM{n}: Period (ARR) must be 1..{maxper}" + (" (TIM2/TIM5 are 32-bit)" if n in TIM_32BIT else
                                                                                  " (16-bit timer; only TIM2 and TIM5 are 32-bit)") + ".")
                per = min(max(per or 1, 1), maxper)
            irq = _bool(t.get("interrupt"), False)
            prio = _int(t.get("priority"), self.def_prio)
            if prio is None or not 0 <= prio <= 15:
                self.errors.append(f"TIM{n}: interrupt priority must be 0..15.")
                prio = self.def_prio
            chans = []
            for ck, cv in (t.get("channels") or {}).items():
                cm = re.fullmatch(r"(?:CH)?(\d)", str(ck).strip().upper())
                ch = int(cm.group(1)) if cm else None
                if ch not in TIM_CH_PINS[n]:
                    self.errors.append(f"TIM{n} has no channel {ck} (channels: {', '.join(map(str, TIM_CH_PINS[n]))}).")
                    continue
                cv = dict(cv or {})
                cmode = str(cv.get("mode") or ("pwm1" if mode == "pwm" else "timing")).lower()
                if cmode not in OC_MODES:
                    self.errors.append(f"TIM{n} CH{ch}: unknown mode '{cv.get('mode')}' ({', '.join(OC_MODES)}).")
                    cmode = "pwm1" if mode == "pwm" else "timing"
                pulse = _int(cv.get("pulse"), 0)
                if pulse is None or pulse < 0 or pulse > maxper:
                    self.errors.append(f"TIM{n} CH{ch}: Pulse must be 0..{maxper}.")
                    pulse = 0
                elif pulse > per + 1:
                    self.notes.append(f"TIM{n} CH{ch}: Pulse {pulse} is larger than Period+1 ({per + 1}) - "
                                      f"{'the output stays at 100 %' if cmode.startswith('pwm') else 'the compare never matches'}.")
                chans.append({"ch": ch, "mode": cmode, "kind": "PWM" if cmode.startswith("pwm") else "OC",
                              "pulse": pulse, "pin": None})
            chans.sort(key=lambda c: c["ch"])
            if mode == "base" and chans:
                self.notes.append(f"TIM{n}: mode is 'base', so its channels are ignored (choose pwm or oc to use them).")
                chans = []
            if mode in ("pwm", "oc") and not chans:
                self.errors.append(f"TIM{n}: mode '{mode}' but no channel is configured - generated as a base timer.")
                mode = "base"
            internal = _bool(t.get("internal_clock"), True) or mode == "base"
            clk = self.clk["tim2"] if n in APB2_TIMERS else self.clk["tim1"]
            tick = clk / (psc + 1)
            upd = tick / (per + 1)
            info = f"TIM{n}: {_mhz(clk)} / {psc + 1} = {_freq(tick)} counter, / {per + 1} = {_freq(upd)} ({_time(1 / upd)} per period)"
            for c in chans:
                if c["kind"] == "PWM":
                    duty = min(c["pulse"], per + 1) / (per + 1) * 100
                    if c["mode"] == "pwm2":
                        duty = 100 - duty
                    info += f"; CH{c['ch']} PWM duty {duty:.4g} %"
            self.notes.append(info + ".")
            if irq and upd > 100_000:
                self.errors.append(f"TIM{n} interrupts {upd:.0f} times per second - that freezes the CPU. Increase Prescaler/Period.")
            if irq and self.rtos and n == 1:
                self.notes.append("TIM1 update interrupt shares TIM1_UP_TIM10_IRQn with the TIM10 HAL time base, "
                                  f"so it gets the time base priority {TICK_PRIORITY}.")
            elif irq and self.rtos and prio < 5:
                self.notes.append(f"TIM{n} interrupt priority is {prio}: with FreeRTOS, FreeRTOS functions (osSemaphoreRelease, "
                                  f"...FromISR) can NOT be called from its callback (needs priority 5..15).")
            self.timers.append({"n": n, "mode": mode, "psc": psc, "per": per, "irq": irq, "prio": prio, "chans": chans,
                                "internal": internal, "h": f"htim{n}"})
        self.timers.sort(key=lambda t: t["n"])
        for t in self.timers:
            t["first_init"] = "Base" if t["internal"] else \
                ("PWM" if any(c["kind"] == "PWM" for c in t["chans"]) else "OC")
            t["post"] = []        # filled by _assign_af: (pin, function)

    def _uarts(self):
        self.uarts = []
        for raw, u in (self.cfg.get("uarts") or {}).items():
            mm = re.fullmatch(r"U?S?ART(\d)", str(raw).strip().upper())
            n = int(mm.group(1)) if mm else None
            if n not in UART_PINS:
                self.errors.append(f"{raw}: only USART1, USART2 and USART6 exist on the STM32F401CCU6.")
                continue
            u = dict(u or {})
            if not _bool(u.get("enabled"), True):
                continue
            baud = _int(u.get("baud"), 115200)
            pclk = self.clk["pclk2"] if n in APB2_UARTS else self.clk["pclk1"]
            if baud is None or baud <= 0:
                self.errors.append(f"USART{n}: invalid baud rate '{u.get('baud')}'.")
                baud = 115200
            elif baud > pclk / 16:
                self.errors.append(f"USART{n}: {baud} baud is too fast for APB{2 if n in APB2_UARTS else 1} = {_mhz(pclk)} "
                                   f"(max {int(pclk / 16)} with 16x oversampling).")
            else:
                div = round(pclk / baud)
                real = pclk / div
                err = abs(real - baud) / baud * 100
                if err > 2:
                    self.notes.append(f"USART{n}: {baud} baud is only reached with {err:.1f} % error at {_mhz(pclk)}.")
            prio = _int(u.get("priority"), self.def_prio)
            if prio is None or not 0 <= prio <= 15:
                self.errors.append(f"USART{n}: interrupt priority must be 0..15.")
                prio = self.def_prio
            irq = _bool(u.get("interrupt"), False)
            if irq and self.rtos and prio < 5:
                self.notes.append(f"USART{n} interrupt priority is {prio}: with FreeRTOS, FreeRTOS functions can NOT be called "
                                  f"from its callbacks (needs priority 5..15).")
            if irq:
                self.notes.append(f"USART{n} global interrupt is enabled. Use HAL_UART_Receive_IT(&huart{n}, ...) / "
                                  f"HAL_UART_Transmit_IT(...) and the HAL_UART_RxCpltCallback()/TxCpltCallback() in USER CODE 4.")
            if n == 6:
                self.notes.append("USART6 works on the real board, but the simulator (Renode) has no USART6 model - "
                                  "its text will not appear in the UART console. Use USART1 or USART2 to test in the simulator.")
            self.uarts.append({"n": n, "baud": baud, "irq": irq, "prio": prio, "h": f"huart{n}", "pins": {}})
        self.uarts.sort(key=lambda u: u["n"])

    def _assign_af(self):
        used = set(self.gpio) | set(self.af_cfg) | set(self.reserved)
        needed = {}   # function -> owner description
        for u in self.uarts:
            for sig in ("TX", "RX"):
                needed[f"USART{u['n']}_{sig}"] = ("uart", u, sig)
        for t in self.timers:
            for c in t["chans"]:
                fn = f"TIM{t['n']}_CH{c['ch']}"
                needs_pin = c["kind"] == "PWM" or c["mode"] != "timing"
                if needs_pin or fn in self.af_req:
                    needed[fn] = ("tim", t, c)
        # explicit af pins for functions that are not configured
        for fn, pins in self.af_req.items():
            if fn not in needed:
                mm = re.match(r"TIM(\d+)_CH(\d)", fn)
                if mm:
                    t = next((t for t in self.timers if t["n"] == int(mm.group(1))), None)
                    why = (f"TIM{mm.group(1)} is not configured" if not t else
                           f"channel {mm.group(2)} of TIM{mm.group(1)} is not configured")
                else:
                    why = f"{fn.split('_')[0]} is not enabled"
                self.errors.append(f"{', '.join(_pin_sort(pins))} set to {fn}, but {why} - the pin will do nothing.")
        # explicit ones first, then defaults (UART first: fewer alternatives)
        order = sorted(needed, key=lambda f: (0 if f.startswith("USART") else 1, f))
        assign = {}
        for fn in order:
            pins = self.af_req.get(fn)
            if pins:
                if len(pins) > 1:
                    self.errors.append(f"{fn} is assigned to {' and '.join(_pin_sort(pins))} - a signal can only use one pin "
                                       f"(using {_pin_sort(pins)[0]}).")
                assign[fn] = _pin_sort(pins)[0]
        for fn in order:
            if fn in assign:
                continue
            kind, owner, x = needed[fn]
            cands = (UART_PINS[owner["n"]][x] if kind == "uart" else TIM_CH_PINS[owner["n"]][x["ch"]])
            free = [p for p in cands if p not in used]
            if not free:
                taken = ", ".join(f"{p} ({self._pin_use(p)})" for p in cands)
                self.errors.append(f"{fn} needs a pin but all possible pins are taken: {taken}.")
                continue
            assign[fn] = free[0]
            used.add(free[0])
            self.af_cfg[free[0]] = {"mode": "af", "af": fn, "pull": "none", "otype": "pp", "speed": None, "level": 0,
                                    "auto": True}
            if free[0] == cands[0]:
                self.notes.append(f"{fn} had no pin assigned - using the CubeMX default pin {free[0]}"
                                  + (f" (alternatives: {', '.join(cands[1:])})" if len(cands) > 1 else "") + ".")
            else:
                self.notes.append(f"{fn} had no pin assigned - using {free[0]} because the default pin {cands[0]} "
                                  f"is taken ({self._pin_use(cands[0])}).")
        for fn, pin in assign.items():
            kind, owner, x = needed[fn]
            if kind == "uart":
                owner["pins"][x] = pin
            else:
                x["pin"] = pin
                owner["post"].append((pin, fn))
        for t in self.timers:
            t["post"].sort(key=lambda pf: PIN_ORDER[pf[0]])
        for u in self.uarts:
            if len(u["pins"]) == 2:
                self.notes.append(f"USART{u['n']}: TX = {u['pins']['TX']}, RX = {u['pins']['RX']}, {u['baud']} baud 8N1 "
                                  f"(text appears in the UART console).")

    def _pin_use(self, p):
        if p in self.reserved:
            return self.reserved[p]
        if p in self.gpio:
            return "GPIO " + self.gpio[p]["mode"]
        if p in self.af_cfg:
            return self.af_cfg[p]["af"]
        return "free"

    def _rtos(self):
        fr = self.cfg.get("freertos") or {}
        self.tasks, self.sems, self.mutexes, self.queues = [], [], [], []
        if not self.rtos:
            return
        names = set()

        def uniq(name, what):
            if not _ident(name):
                self.errors.append(f"FreeRTOS {what} name '{name}' is not a valid C name.")
                return False
            if name in names:
                self.errors.append(f"FreeRTOS: the name '{name}' is used twice.")
                return False
            names.add(name)
            return True

        tasks = fr.get("tasks")
        if not tasks:
            tasks = default_config()["freertos"]["tasks"]
        entries = set()
        for i, t in enumerate(tasks):
            t = dict(t or {})
            name = str(t.get("name") or ("defaultTask" if i == 0 else f"myTask{i + 1:02d}"))
            entry = str(t.get("entry") or ("StartDefaultTask" if i == 0 else f"StartTask{i + 1:02d}"))
            if not uniq(name, "task"):
                continue
            if not _ident(entry) or entry in entries or entry in names:
                self.errors.append(f"Task '{name}': entry function '{entry}' is not a valid/unique C name.")
                continue
            entries.add(entry)
            prio = str(t.get("priority") or "osPriorityNormal")
            if not re.fullmatch(r"osPriority(Idle|Low[1-7]?|BelowNormal[1-7]?|Normal[1-7]?|AboveNormal[1-7]?|High[1-7]?|"
                                r"Realtime[1-7]?)", prio):
                self.errors.append(f"Task '{name}': unknown priority '{prio}' (e.g. osPriorityNormal, osPriorityAboveNormal).")
                prio = "osPriorityNormal"
            stack = _int(t.get("stack"), 128)
            if stack is None or stack <= 0:
                self.errors.append(f"Task '{name}': invalid stack size '{t.get('stack')}' (words).")
                stack = 128
            elif stack < 128:
                self.notes.append(f"Task '{name}': stack {stack} words is below the FreeRTOS minimum (128) - it may overflow.")
            self.tasks.append({"name": name, "entry": entry, "prio": prio, "stack": stack})
        for s in fr.get("semaphores") or []:
            s = dict(s or {})
            name = str(s.get("name") or f"myBinarySem{len(self.sems) + 1:02d}")
            if not uniq(name, "semaphore"):
                continue
            mx, ini = _int(s.get("max"), 1), _int(s.get("initial"), 0 if _int(s.get("max"), 1) == 1 else None)
            if mx is None or mx < 1:
                self.errors.append(f"Semaphore '{name}': max count must be >= 1.")
                mx = 1
            if ini is None:
                ini = mx
            if not 0 <= ini <= mx:
                self.errors.append(f"Semaphore '{name}': initial count must be 0..{mx}.")
                ini = min(max(ini, 0), mx)
            self.sems.append({"name": name, "max": mx, "initial": ini})
        for s in fr.get("mutexes") or []:
            s = dict(s or {})
            name = str(s.get("name") or f"myMutex{len(self.mutexes) + 1:02d}")
            if uniq(name, "mutex"):
                self.mutexes.append({"name": name})
        for s in fr.get("queues") or []:
            s = dict(s or {})
            name = str(s.get("name") or f"myQueue{len(self.queues) + 1:02d}")
            if not uniq(name, "queue"):
                continue
            ln = _int(s.get("length"), 16)
            if ln is None or ln < 1:
                self.errors.append(f"Queue '{name}': length must be >= 1.")
                ln = 16
            it = str(s.get("item_type") or "uint16_t").strip()
            if not re.fullmatch(r"[A-Za-z_][\w ]*\**", it):
                self.errors.append(f"Queue '{name}': item type '{it}' is not a C type.")
                it = "uint16_t"
            self.queues.append({"name": name, "length": ln, "type": it})
        heap = sum(t["stack"] * 4 + 100 for t in self.tasks) + sum(q["length"] * 4 + 100 for q in self.queues) + \
            100 * (len(self.sems) + len(self.mutexes)) + 1500
        if heap > 15360:
            self.notes.append(f"FreeRTOS needs about {heap} bytes of heap; the CubeMX default TOTAL_HEAP_SIZE is 15360 - "
                              f"increase it in CubeMX (FREERTOS > Config parameters) or osThreadNew() returns NULL.")
        self.notes.append("FreeRTOS (CMSIS_V2): HAL time base is TIM10 (SysTick belongs to FreeRTOS), "
                          "interrupts that call FreeRTOS functions need priority 5..15.")

    def _check_exti(self):
        lines = {}
        for p, d in self.gpio.items():
            if d["mode"] in EXTI_MODE:
                lines.setdefault(_pin_parts(p)[1], []).append(p)
                if self.rtos and d["priority"] < 5:
                    self.notes.append(f"{p} EXTI priority is {d['priority']}: with FreeRTOS, FreeRTOS functions "
                                      f"(osSemaphoreRelease, ...FromISR) called from HAL_GPIO_EXTI_Callback would stop the "
                                      f"program - use priority 5..15 (CubeMX default with FreeRTOS is 5).")
        for n, ps in lines.items():
            if len(ps) > 1:
                self.errors.append(f"{' and '.join(_pin_sort(ps))} can not both be EXTI pins: there is only one EXTI line {n} "
                                   f"(PA{n}, PB{n}, PC{n} share it).")
        if lines:
            self.notes.append("EXTI pins: write HAL_GPIO_EXTI_Callback(uint16_t GPIO_Pin) in USER CODE 4 "
                              "(the IRQ handler in stm32f4xx_it.c is generated automatically).")

    def _starts(self):
        if not _bool((self.cfg.get("extras") or {}).get("start_calls"), True):
            return
        for t in self.timers:
            h = t["h"]
            if t["irq"]:
                self.start_calls.append(f"HAL_TIM_Base_Start_IT(&{h});")
            elif not t["chans"]:
                self.start_calls.append(f"HAL_TIM_Base_Start(&{h});")
            for c in t["chans"]:
                if c["kind"] == "PWM":
                    self.start_calls.append(f"HAL_TIM_PWM_Start(&{h}, TIM_CHANNEL_{c['ch']});")
                elif c["pin"]:
                    self.start_calls.append(f"HAL_TIM_OC_Start(&{h}, TIM_CHANNEL_{c['ch']});")

    # ------------------------------------------------------------------ pin naming
    def _pin_name(self, p):
        return f"{self.labels[p]}_Pin" if p in self.labels else p

    def _pin_expr(self, p):
        return f"{self.labels[p]}_Pin" if p in self.labels else f"GPIO_PIN_{_pin_parts(p)[1]}"

    def _port_expr(self, pins):
        if len(pins) == 1 and pins[0] in self.labels:
            return f"{self.labels[pins[0]]}_GPIO_Port"
        return f"GPIO{pins[0][1]}"

    def _pins_expr(self, pins):
        return "|".join(self._pin_expr(p) for p in sorted(pins, key=lambda p: _pin_parts(p)[1]))

    def _ports_used(self):
        pins = set(self.gpio) | set(self.af_cfg) | set(self.reserved)
        out = []
        for p in _pin_sort(pins):
            if p[1] not in out:
                out.append(p[1])
        return out

    # ------------------------------------------------------------------ main.c
    def main_c(self):
        L = []
        a = L.append
        tims, uarts, rt = self.timers, self.uarts, self.rtos
        a("/* USER CODE BEGIN Header */")
        a("/**")
        a("  ******************************************************************************")
        a("  * @file           : main.c")
        a("  * @brief          : Main program body")
        a(COPYRIGHT)
        a("/* USER CODE END Header */")
        a("/* Includes ------------------------------------------------------------------*/")
        a('#include "main.h"')
        if rt:
            a('#include "cmsis_os.h"')
        a("")
        a("/* Private includes ----------------------------------------------------------*/")
        a("/* USER CODE BEGIN Includes */")
        a("")
        a("/* USER CODE END Includes */")
        a("")
        for title, sec in (("Private typedef", "PTD"), ("Private define", "PD"), ("Private macro", "PM")):
            a(f"/* {title} " + "-" * (75 - len(title) - 4) + "*/")
            a(f"/* USER CODE BEGIN {sec} */")
            a("")
            a(f"/* USER CODE END {sec} */")
            a("")
        a("/* Private variables ---------------------------------------------------------*/")
        if tims:
            for t in tims:
                a(f"TIM_HandleTypeDef {t['h']};")
            a("")
        if uarts:
            for u in uarts:
                a(f"UART_HandleTypeDef {u['h']};")
            a("")
        if rt:
            for t in self.tasks:
                a(f"/* Definitions for {t['name']} */")
                a(f"osThreadId_t {t['name']}Handle;")
                a(f"const osThreadAttr_t {t['name']}_attributes = {{")
                a(f'  .name = "{t["name"]}",')
                a(f"  .stack_size = {t['stack']} * 4,")
                a(f"  .priority = (osPriority_t) {t['prio']},")
                a("};")
            for kind, lst in (("osMessageQueue", self.queues), ("osMutex", self.mutexes), ("osSemaphore", self.sems)):
                for o in lst:
                    a(f"/* Definitions for {o['name']} */")
                    a(f"{kind}Id_t {o['name']}Handle;")
                    a(f"const {kind}Attr_t {o['name']}_attributes = {{")
                    a(f'  .name = "{o["name"]}"')
                    a("};")
        elif not tims and not uarts:
            a("")
        a("/* USER CODE BEGIN PV */")
        a("")
        a("/* USER CODE END PV */")
        a("")
        a("/* Private function prototypes -----------------------------------------------*/")
        a("void SystemClock_Config(void);")
        a("static void MX_GPIO_Init(void);")
        for t in tims:
            a(f"static void MX_TIM{t['n']}_Init(void);")
        for u in uarts:
            a(f"static void MX_USART{u['n']}_UART_Init(void);")
        if rt:
            for t in self.tasks:
                a(f"void {t['entry']}(void *argument);")
            a("")
        a("/* USER CODE BEGIN PFP */")
        a("")
        a("/* USER CODE END PFP */")
        a("")
        a("/* Private user code ---------------------------------------------------------*/")
        a("/* USER CODE BEGIN 0 */")
        a("")
        a("/* USER CODE END 0 */")
        a("")
        a("/**")
        a("  * @brief  The application entry point.")
        a("  * @retval int")
        a("  */")
        a("int main(void)")
        a("{")
        a("")
        a("  /* USER CODE BEGIN 1 */")
        a("")
        a("  /* USER CODE END 1 */")
        a("")
        a("  /* MCU Configuration--------------------------------------------------------*/")
        a("")
        a("  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */")
        a("  HAL_Init();")
        a("")
        a("  /* USER CODE BEGIN Init */")
        a("")
        a("  /* USER CODE END Init */")
        a("")
        a("  /* Configure the system clock */")
        a("  SystemClock_Config();")
        a("")
        a("  /* USER CODE BEGIN SysInit */")
        a("")
        a("  /* USER CODE END SysInit */")
        a("")
        a("  /* Initialize all configured peripherals */")
        a("  MX_GPIO_Init();")
        for t in tims:
            a(f"  MX_TIM{t['n']}_Init();")
        for u in uarts:
            a(f"  MX_USART{u['n']}_UART_Init();")
        a("  /* USER CODE BEGIN 2 */")
        if self.start_calls:
            for s in self.start_calls:
                a("  " + s)
        else:
            a("")
        a("  /* USER CODE END 2 */")
        a("")
        if rt:
            a("  /* Init scheduler */")
            a("  osKernelInitialize();")
            a("")
            if self.mutexes:
                a("  /* Create the mutex(es) */")
                for o in self.mutexes:
                    a(f"  /* creation of {o['name']} */")
                    a(f"  {o['name']}Handle = osMutexNew(&{o['name']}_attributes);")
                a("")
            a("  /* USER CODE BEGIN RTOS_MUTEX */")
            a("  /* add mutexes, ... */")
            a("  /* USER CODE END RTOS_MUTEX */")
            a("")
            if self.sems:
                a("  /* Create the semaphores(s) */")
                for o in self.sems:
                    a(f"  /* creation of {o['name']} */")
                    a(f"  {o['name']}Handle = osSemaphoreNew({o['max']}, {o['initial']}, &{o['name']}_attributes);")
                a("")
            a("  /* USER CODE BEGIN RTOS_SEMAPHORES */")
            a("  /* add semaphores, ... */")
            a("  /* USER CODE END RTOS_SEMAPHORES */")
            a("")
            a("  /* USER CODE BEGIN RTOS_TIMERS */")
            a("  /* start timers, add new ones, ... */")
            a("  /* USER CODE END RTOS_TIMERS */")
            a("")
            if self.queues:
                a("  /* Create the queue(s) */")
                for o in self.queues:
                    a(f"  /* creation of {o['name']} */")
                    a(f"  {o['name']}Handle = osMessageQueueNew ({o['length']}, sizeof({o['type']}), &{o['name']}_attributes);")
                a("")
            a("  /* USER CODE BEGIN RTOS_QUEUES */")
            a("  /* add queues, ... */")
            a("  /* USER CODE END RTOS_QUEUES */")
            a("")
            a("  /* Create the thread(s) */")
            for t in self.tasks:
                a(f"  /* creation of {t['name']} */")
                a(f"  {t['name']}Handle = osThreadNew({t['entry']}, NULL, &{t['name']}_attributes);")
                a("")
            a("  /* USER CODE BEGIN RTOS_THREADS */")
            a("  /* add threads, ... */")
            a("  /* USER CODE END RTOS_THREADS */")
            a("")
            a("  /* USER CODE BEGIN RTOS_EVENTS */")
            a("  /* add events, ... */")
            a("  /* USER CODE END RTOS_EVENTS */")
            a("")
            a("  /* Start scheduler */")
            a("  osKernelStart();")
            a("")
            a("  /* We should never get here as control is now taken by the scheduler */")
            a("")
        a("  /* Infinite loop */")
        a("  /* USER CODE BEGIN WHILE */")
        a("  while (1)")
        a("  {")
        a("    /* USER CODE END WHILE */")
        a("")
        a("    /* USER CODE BEGIN 3 */")
        a("  }")
        a("  /* USER CODE END 3 */")
        a("}")
        a("")
        L += self._system_clock()
        for t in tims:
            L += self._tim_init(t)
        for u in uarts:
            L += self._uart_init(u)
        L += self._gpio_init()
        a("/* USER CODE BEGIN 4 */")
        a("")
        a("/* USER CODE END 4 */")
        a("")
        if rt:
            for i, t in enumerate(self.tasks):
                sec = "5" if i == 0 else t["entry"]
                a(f"/* USER CODE BEGIN Header_{t['entry']} */")
                if i == 0:
                    a("/**")
                    a(f"  * @brief  Function implementing the {t['name']} thread.")
                    a("  * @param  argument: Not used")
                    a("  * @retval None")
                    a("  */")
                else:
                    a("/**")
                    a(f"* @brief Function implementing the {t['name']} thread.")
                    a("* @param argument: Not used")
                    a("* @retval None")
                    a("*/")
                a(f"/* USER CODE END Header_{t['entry']} */")
                a(f"void {t['entry']}(void *argument)")
                a("{")
                a(f"  /* USER CODE BEGIN {sec} */")
                a("  /* Infinite loop */")
                a("  for(;;)")
                a("  {")
                a("    osDelay(1);")
                a("  }")
                a(f"  /* USER CODE END {sec} */")
                a("}")
                a("")
            a("/**")
            a("  * @brief  Period elapsed callback in non blocking mode")
            a(f"  * @note   This function is called  when TIM{TIMEBASE_TIM} interrupt took place, inside")
            a("  * HAL_TIM_IRQHandler(). It makes a direct call to HAL_IncTick() to increment")
            a('  * a global variable "uwTick" used as application time base.')
            a("  * @param  htim : TIM handle")
            a("  * @retval None")
            a("  */")
            a("void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)")
            a("{")
            a("  /* USER CODE BEGIN Callback 0 */")
            a("")
            a("  /* USER CODE END Callback 0 */")
            a(f"  if (htim->Instance == TIM{TIMEBASE_TIM})")
            a("  {")
            a("    HAL_IncTick();")
            a("  }")
            a("  /* USER CODE BEGIN Callback 1 */")
            a("")
            a("  /* USER CODE END Callback 1 */")
            a("}")
            a("")
        a("/**")
        a("  * @brief  This function is executed in case of error occurrence.")
        a("  * @retval None")
        a("  */")
        a("void Error_Handler(void)")
        a("{")
        a("  /* USER CODE BEGIN Error_Handler_Debug */")
        a("  /* User can add his own implementation to report the HAL error return state */")
        a("  __disable_irq();")
        a("  while (1)")
        a("  {")
        a("  }")
        a("  /* USER CODE END Error_Handler_Debug */")
        a("}")
        a("")
        a("#ifdef  USE_FULL_ASSERT")
        a("/**")
        a("  * @brief  Reports the name of the source file and the source line number")
        a("  *         where the assert_param error has occurred.")
        a("  * @param  file: pointer to the source file name")
        a("  * @param  line: assert_param error line source number")
        a("  * @retval None")
        a("  */")
        a("void assert_failed(uint8_t *file, uint32_t line)")
        a("{")
        a("  /* USER CODE BEGIN 6 */")
        a("  /* User can add his own implementation to report the file name and line number,")
        a('     ex: printf("Wrong parameters value: file %s on line %d\\r\\n", file, line) */')
        a("  /* USER CODE END 6 */")
        a("}")
        a("#endif /* USE_FULL_ASSERT */")
        return "\n".join(L) + "\n"

    def _system_clock(self):
        c = self.clk
        L = ["/**", "  * @brief System Clock Configuration", "  * @retval None", "  */",
             "void SystemClock_Config(void)", "{",
             "  RCC_OscInitTypeDef RCC_OscInitStruct = {0};",
             "  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};", "",
             "  /** Configure the main internal regulator output voltage", "  */",
             "  __HAL_RCC_PWR_CLK_ENABLE();",
             "  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE2);", "",
             "  /** Initializes the RCC Oscillators according to the specified parameters",
             "  * in the RCC_OscInitTypeDef structure.", "  */"]
        if c["hse_used"]:
            L += ["  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;",
                  "  RCC_OscInitStruct.HSEState = RCC_HSE_ON;"]
        else:
            L += ["  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSI;",
                  "  RCC_OscInitStruct.HSIState = RCC_HSI_ON;",
                  "  RCC_OscInitStruct.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;"]
        if c["pll_used"]:
            L += ["  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;",
                  f"  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_{c['pll_src']};",
                  f"  RCC_OscInitStruct.PLL.PLLM = {c['m']};",
                  f"  RCC_OscInitStruct.PLL.PLLN = {c['n']};",
                  f"  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV{c['p']};",
                  f"  RCC_OscInitStruct.PLL.PLLQ = {c['q']};"]
        else:
            L += ["  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_NONE;"]
        L += _if_error("HAL_RCC_OscConfig(&RCC_OscInitStruct)")
        src = {"HSI": "RCC_SYSCLKSOURCE_HSI", "HSE": "RCC_SYSCLKSOURCE_HSE", "PLL": "RCC_SYSCLKSOURCE_PLLCLK"}[c["src"]]
        L += ["", "  /** Initializes the CPU, AHB and APB buses clocks", "  */",
              "  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK",
              "                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;",
              f"  RCC_ClkInitStruct.SYSCLKSource = {src};",
              f"  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV{c['ahb']};",
              f"  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV{c['apb1']};",
              f"  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV{c['apb2']};", ""]
        L += _if_error(f"HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_{c['latency']})")
        L += ["}", ""]
        return L

    def _tim_init(self, t):
        n, h = t["n"], t["h"]
        has_pwm = any(c["kind"] == "PWM" for c in t["chans"])
        has_oc = any(c["kind"] == "OC" for c in t["chans"])
        clocksrc = t["internal"] and n not in (10, 11)
        master = n in (1, 2, 3, 4, 5)
        advanced = n == 1
        L = ["/**", f"  * @brief TIM{n} Initialization Function", "  * @param None", "  * @retval None", "  */",
             f"static void MX_TIM{n}_Init(void)", "{", "",
             f"  /* USER CODE BEGIN TIM{n}_Init 0 */", "", f"  /* USER CODE END TIM{n}_Init 0 */", ""]
        if clocksrc:
            L.append("  TIM_ClockConfigTypeDef sClockSourceConfig = {0};")
        if master:
            L.append("  TIM_MasterConfigTypeDef sMasterConfig = {0};")
        if t["chans"]:
            L.append("  TIM_OC_InitTypeDef sConfigOC = {0};")
        if advanced and t["chans"]:
            L.append("  TIM_BreakDeadTimeConfigTypeDef sBreakDeadTimeConfig = {0};")
        if len(L) > 12:
            L.append("")
        L += [f"  /* USER CODE BEGIN TIM{n}_Init 1 */", "", f"  /* USER CODE END TIM{n}_Init 1 */",
              f"  {h}.Instance = TIM{n};",
              f"  {h}.Init.Prescaler = {t['psc']};",
              f"  {h}.Init.CounterMode = TIM_COUNTERMODE_UP;",
              f"  {h}.Init.Period = {t['per']};",
              f"  {h}.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;"]
        if advanced:
            L.append(f"  {h}.Init.RepetitionCounter = 0;")
        L.append(f"  {h}.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_DISABLE;")
        if t["internal"]:
            L += _if_error(f"HAL_TIM_Base_Init(&{h})")
        if clocksrc:
            L.append("  sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL;")
            L += _if_error(f"HAL_TIM_ConfigClockSource(&{h}, &sClockSourceConfig)")
        if has_pwm:
            L += _if_error(f"HAL_TIM_PWM_Init(&{h})")
        if has_oc:
            L += _if_error(f"HAL_TIM_OC_Init(&{h})")
        if master:
            L += ["  sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;",
                  "  sMasterConfig.MasterSlaveMode = TIM_MASTERSLAVEMODE_DISABLE;"]
            L += _if_error(f"HAL_TIMEx_MasterConfigSynchronization(&{h}, &sMasterConfig)")
        prev = {}
        for c in t["chans"]:
            fields = [("OCMode", OC_MODES[c["mode"]]), ("Pulse", str(c["pulse"])), ("OCPolarity", "TIM_OCPOLARITY_HIGH")]
            if advanced:
                fields.append(("OCNPolarity", "TIM_OCNPOLARITY_HIGH"))
            fields.append(("OCFastMode", "TIM_OCFAST_DISABLE"))
            if advanced:
                fields += [("OCIdleState", "TIM_OCIDLESTATE_RESET"), ("OCNIdleState", "TIM_OCNIDLESTATE_RESET")]
            for k, v in fields:
                if prev.get(k) != v:
                    L.append(f"  sConfigOC.{k} = {v};")
                    prev[k] = v
            fn = "HAL_TIM_PWM_ConfigChannel" if c["kind"] == "PWM" else "HAL_TIM_OC_ConfigChannel"
            L += _if_error(f"{fn}(&{h}, &sConfigOC, TIM_CHANNEL_{c['ch']})")
        if advanced and t["chans"]:
            L += ["  sBreakDeadTimeConfig.OffStateRunMode = TIM_OSSR_DISABLE;",
                  "  sBreakDeadTimeConfig.OffStateIDLEMode = TIM_OSSI_DISABLE;",
                  "  sBreakDeadTimeConfig.LockLevel = TIM_LOCKLEVEL_OFF;",
                  "  sBreakDeadTimeConfig.DeadTime = 0;",
                  "  sBreakDeadTimeConfig.BreakState = TIM_BREAK_DISABLE;",
                  "  sBreakDeadTimeConfig.BreakPolarity = TIM_BREAKPOLARITY_HIGH;",
                  "  sBreakDeadTimeConfig.AutomaticOutput = TIM_AUTOMATICOUTPUT_DISABLE;"]
            L += _if_error(f"HAL_TIMEx_ConfigBreakDeadTime(&{h}, &sBreakDeadTimeConfig)")
        L += [f"  /* USER CODE BEGIN TIM{n}_Init 2 */", "", f"  /* USER CODE END TIM{n}_Init 2 */"]
        if t["post"]:
            L.append(f"  HAL_TIM_MspPostInit(&{h});")
        L += ["", "}", ""]
        return L

    def _uart_init(self, u):
        n, h = u["n"], u["h"]
        L = ["/**", f"  * @brief USART{n} Initialization Function", "  * @param None", "  * @retval None", "  */",
             f"static void MX_USART{n}_UART_Init(void)", "{", "",
             f"  /* USER CODE BEGIN USART{n}_Init 0 */", "", f"  /* USER CODE END USART{n}_Init 0 */", "",
             f"  /* USER CODE BEGIN USART{n}_Init 1 */", "", f"  /* USER CODE END USART{n}_Init 1 */",
             f"  {h}.Instance = USART{n};",
             f"  {h}.Init.BaudRate = {u['baud']};",
             f"  {h}.Init.WordLength = UART_WORDLENGTH_8B;",
             f"  {h}.Init.StopBits = UART_STOPBITS_1;",
             f"  {h}.Init.Parity = UART_PARITY_NONE;",
             f"  {h}.Init.Mode = UART_MODE_TX_RX;",
             f"  {h}.Init.HwFlowCtl = UART_HWCONTROL_NONE;",
             f"  {h}.Init.OverSampling = UART_OVERSAMPLING_16;"]
        L += _if_error(f"HAL_UART_Init(&{h})")
        L += [f"  /* USER CODE BEGIN USART{n}_Init 2 */", "", f"  /* USER CODE END USART{n}_Init 2 */", "", "}", ""]
        return L

    def _gpio_init(self):
        gp = self.gpio
        L = ["/**", "  * @brief GPIO Initialization Function", "  * @param None", "  * @retval None", "  */",
             "static void MX_GPIO_Init(void)", "{"]
        if gp:
            L.append("  GPIO_InitTypeDef GPIO_InitStruct = {0};")
        L += ["/* USER CODE BEGIN MX_GPIO_Init_1 */", "/* USER CODE END MX_GPIO_Init_1 */", ""]
        ports = self._ports_used()
        if ports:
            L.append("  /* GPIO Ports Clock Enable */")
            for p in ports:
                L.append(f"  __HAL_RCC_GPIO{p}_CLK_ENABLE();")
            L.append("")
        outs = [p for p in _pin_sort(gp) if gp[p]["mode"] == "output"]
        for port in ports:
            for lvl in (0, 1):
                ps = [p for p in outs if p[1] == port and gp[p]["level"] == lvl]
                if ps:
                    L += ["  /*Configure GPIO pin Output Level */",
                          f"  HAL_GPIO_WritePin({self._port_expr(ps)}, {self._pins_expr(ps)}, "
                          f"{'GPIO_PIN_SET' if lvl else 'GPIO_PIN_RESET'});", ""]
        groups = {}
        for p in _pin_sort(gp):
            d = gp[p]
            if d["mode"] == "output":
                mode = "GPIO_MODE_OUTPUT_OD" if d["otype"] == "od" else "GPIO_MODE_OUTPUT_PP"
                key = (p[1], mode, PULL[d["pull"]], SPEED[d["speed"] or "low"])
            elif d["mode"] == "input":
                key = (p[1], "GPIO_MODE_INPUT", PULL[d["pull"]], None)
            elif d["mode"] == "analog":
                key = (p[1], "GPIO_MODE_ANALOG", "GPIO_NOPULL", None)
            else:
                key = (p[1], EXTI_MODE[d["mode"]], PULL[d["pull"]], None)
            groups.setdefault(key, []).append(p)
        for (port, mode, pull, speed), ps in groups.items():
            ps = sorted(ps, key=lambda p: _pin_parts(p)[1])
            names = " ".join(self._pin_name(p) for p in ps)
            L += [f"  /*Configure GPIO pin{'s' if len(ps) > 1 else ''} : {names} */",
                  f"  GPIO_InitStruct.Pin = {self._pins_expr(ps)};",
                  f"  GPIO_InitStruct.Mode = {mode};",
                  f"  GPIO_InitStruct.Pull = {pull};"]
            if speed:
                L.append(f"  GPIO_InitStruct.Speed = {speed};")
            L += [f"  HAL_GPIO_Init({self._port_expr(ps)}, &GPIO_InitStruct);", ""]
        vecs = {}
        for p in sorted(gp, key=lambda p: _pin_parts(p)[1]):
            if gp[p]["mode"] in EXTI_MODE:
                vecs.setdefault(_exti_irqn(_pin_parts(p)[1]), []).append(p)
        if vecs:
            L.append("  /* EXTI interrupt init*/")
            order = ["EXTI0_IRQn", "EXTI1_IRQn", "EXTI2_IRQn", "EXTI3_IRQn", "EXTI4_IRQn", "EXTI9_5_IRQn", "EXTI15_10_IRQn"]
            for v in order:
                ps = vecs.get(v)
                if not ps:
                    continue
                prios = {gp[p]["priority"] for p in ps}
                if len(prios) > 1:
                    self.notes.append(f"{', '.join(ps)} share the interrupt {v} - one priority ({gp[ps[0]]['priority']}) is used for all.")
                name = f"{self.labels[ps[0]]}_EXTI_IRQn" if len(ps) == 1 and ps[0] in self.labels else v
                L += [f"  HAL_NVIC_SetPriority({name}, {gp[ps[0]]['priority']}, 0);",
                      f"  HAL_NVIC_EnableIRQ({name});", ""]
        L += ["/* USER CODE BEGIN MX_GPIO_Init_2 */", "/* USER CODE END MX_GPIO_Init_2 */", "}", ""]
        return L

    # ------------------------------------------------------------------ main.h
    def main_h(self):
        L = ["/* USER CODE BEGIN Header */", "/**",
             "  ******************************************************************************",
             "  * @file           : main.h",
             "  * @brief          : Header for main.c file.",
             "  *                   This file contains the common defines of the application.",
             COPYRIGHT, "/* USER CODE END Header */", "",
             "/* Define to prevent recursive inclusion -------------------------------------*/",
             "#ifndef __MAIN_H", "#define __MAIN_H", "",
             "#ifdef __cplusplus", 'extern "C" {', "#endif", "",
             "/* Includes ------------------------------------------------------------------*/",
             '#include "stm32f4xx_hal.h"', "",
             "/* Private includes ----------------------------------------------------------*/",
             "/* USER CODE BEGIN Includes */", "", "/* USER CODE END Includes */", "",
             "/* Exported types ------------------------------------------------------------*/",
             "/* USER CODE BEGIN ET */", "", "/* USER CODE END ET */", "",
             "/* Exported constants --------------------------------------------------------*/",
             "/* USER CODE BEGIN EC */", "", "/* USER CODE END EC */", "",
             "/* Exported macro ------------------------------------------------------------*/",
             "/* USER CODE BEGIN EM */", "", "/* USER CODE END EM */", ""]
        if any(t["post"] for t in self.timers):
            L += ["void HAL_TIM_MspPostInit(TIM_HandleTypeDef *htim);", ""]
        L += ["/* Exported functions prototypes ---------------------------------------------*/",
              "void Error_Handler(void);", "",
              "/* USER CODE BEGIN EFP */", "", "/* USER CODE END EFP */", "",
              "/* Private defines -----------------------------------------------------------*/"]
        allpins = {**self.af_cfg, **self.gpio}
        for p in _pin_sort(allpins):
            if p in self.labels:
                lab = self.labels[p]
                L += [f"#define {lab}_Pin GPIO_PIN_{_pin_parts(p)[1]}", f"#define {lab}_GPIO_Port GPIO{p[1]}"]
                if p in self.gpio and self.gpio[p]["mode"] in EXTI_MODE:
                    L.append(f"#define {lab}_EXTI_IRQn {_exti_irqn(_pin_parts(p)[1])}")
        L += ["", "/* USER CODE BEGIN Private defines */", "", "/* USER CODE END Private defines */", "",
              "#ifdef __cplusplus", "}", "#endif", "", "#endif /* __MAIN_H */"]
        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------ stm32f4xx_hal_msp.c
    def _tim_irqs(self, t):
        if not t["irq"]:
            return []
        n = t["n"]
        if n == 1:
            v = ["TIM1_UP_TIM10_IRQn"] + (["TIM1_CC_IRQn"] if t["chans"] else [])
        else:
            v = {9: ["TIM1_BRK_TIM9_IRQn"], 10: ["TIM1_UP_TIM10_IRQn"], 11: ["TIM1_TRG_COM_TIM11_IRQn"]}.get(n, [f"TIM{n}_IRQn"])
        return v

    def _irq_prio(self, t, v):
        if self.rtos and v == "TIM1_UP_TIM10_IRQn":
            return TICK_PRIORITY
        return t["prio"]

    def _af_gpio_block(self, owner, pairs, ind="    "):
        """pairs: [(pin, function)] -> clock enables, mapping comment, HAL_GPIO_Init blocks."""
        L = []
        ports = []
        for p, _ in pairs:
            if p[1] not in ports:
                ports.append(p[1])
        for port in ports:
            L.append(f"{ind}__HAL_RCC_GPIO{port}_CLK_ENABLE();")
        L.append(f"{ind}/**{owner} GPIO Configuration")
        for p, fn in pairs:
            L.append(f"{ind}{p:<8}------> {fn}")
        L.append(f"{ind}*/")
        groups = {}
        for p, fn in pairs:
            d = self.af_cfg[p]
            is_uart = fn.startswith("USART")
            af = AF_TABLE[p][fn]
            speed = SPEED[d.get("speed") or ("very_high" if is_uart else "low")]
            mode = "GPIO_MODE_AF_OD" if d.get("otype") == "od" else "GPIO_MODE_AF_PP"
            per = fn.split("_")[0]
            groups.setdefault((p[1], mode, PULL[d.get("pull") or "none"], speed, f"GPIO_AF{af}_{per}"), []).append(p)
        first = True
        for (port, mode, pull, speed, afn), ps in groups.items():
            if not first:
                L.append("")
            first = False
            L += [f"{ind}GPIO_InitStruct.Pin = {self._pins_expr(ps)};",
                  f"{ind}GPIO_InitStruct.Mode = {mode};",
                  f"{ind}GPIO_InitStruct.Pull = {pull};",
                  f"{ind}GPIO_InitStruct.Speed = {speed};",
                  f"{ind}GPIO_InitStruct.Alternate = {afn};",
                  f"{ind}HAL_GPIO_Init({self._port_expr(ps)}, &GPIO_InitStruct);"]
        return L

    def msp_c(self):
        L = ["/* USER CODE BEGIN Header */", "/**",
             "  ******************************************************************************",
             "  * @file         stm32f4xx_hal_msp.c",
             "  * @brief        This file provides code for the MSP Initialization",
             "  *               and de-Initialization codes.",
             COPYRIGHT, "/* USER CODE END Header */", "",
             "/* Includes ------------------------------------------------------------------*/",
             '#include "main.h"',
             "/* USER CODE BEGIN Includes */", "", "/* USER CODE END Includes */", ""]
        for title, sec in (("Private typedef", "TD"), ("Private define", "Define"), ("Private macro", "Macro"),
                           ("Private variables", "PV"), ("Private function prototypes", "PFP"),
                           ("External functions", "ExternalFunctions")):
            L += [f"/* {title} " + "-" * (75 - len(title) - 4) + "*/", f"/* USER CODE BEGIN {sec} */", "",
                  f"/* USER CODE END {sec} */", ""]
        L += ["/* USER CODE BEGIN 0 */", "", "/* USER CODE END 0 */", ""]
        has_post = any(t["post"] for t in self.timers)
        if has_post:
            L.append("void HAL_TIM_MspPostInit(TIM_HandleTypeDef *htim);")
        L += ["                    /**", "  * Initializes the Global MSP.", "  */", "void HAL_MspInit(void)", "{", "",
              "  /* USER CODE BEGIN MspInit 0 */", "", "  /* USER CODE END MspInit 0 */", "",
              "  __HAL_RCC_SYSCFG_CLK_ENABLE();", "  __HAL_RCC_PWR_CLK_ENABLE();", "",
              "  /* System interrupt init*/"]
        if self.rtos:
            L += ["  /* PendSV_IRQn interrupt configuration */", "  HAL_NVIC_SetPriority(PendSV_IRQn, 15, 0);"]
        L += ["", "  /* USER CODE BEGIN MspInit 1 */", "", "  /* USER CODE END MspInit 1 */", "}", ""]

        kinds = (("Base", "TIM_Base", "htim_base"), ("PWM", "TIM_PWM", "htim_pwm"), ("OC", "TIM_OC", "htim_oc"))
        for kind, title, arg in kinds:
            ts = [t for t in self.timers if t["first_init"] == kind]
            if not ts:
                continue
            L += ["/**", f"* @brief {title} MSP Initialization",
                  "* This function configures the hardware resources used in this example",
                  f"* @param {arg}: {title} handle pointer", "* @retval None", "*/",
                  f"void HAL_TIM_{kind}_MspInit(TIM_HandleTypeDef* {arg})", "{"]
            for i, t in enumerate(ts):
                n = t["n"]
                L += [f"  {'if' if i == 0 else 'else if'}({arg}->Instance==TIM{n})", "  {",
                      f"  /* USER CODE BEGIN TIM{n}_MspInit 0 */", "", f"  /* USER CODE END TIM{n}_MspInit 0 */",
                      "    /* Peripheral clock enable */", f"    __HAL_RCC_TIM{n}_CLK_ENABLE();"]
                irqs = self._tim_irqs(t)
                if irqs:
                    L.append(f"    /* TIM{n} interrupt Init */")
                    for v in irqs:
                        L += [f"    HAL_NVIC_SetPriority({v}, {self._irq_prio(t, v)}, 0);", f"    HAL_NVIC_EnableIRQ({v});"]
                L += [f"  /* USER CODE BEGIN TIM{n}_MspInit 1 */", "", f"  /* USER CODE END TIM{n}_MspInit 1 */", "  }"]
            L += ["", "}", ""]

        if has_post:
            L += ["void HAL_TIM_MspPostInit(TIM_HandleTypeDef* htim)", "{", "  GPIO_InitTypeDef GPIO_InitStruct = {0};"]
            i = 0
            for t in self.timers:
                if not t["post"]:
                    continue
                n = t["n"]
                L += [f"  {'if' if i == 0 else 'else if'}(htim->Instance==TIM{n})", "  {",
                      f"  /* USER CODE BEGIN TIM{n}_MspPostInit 0 */", "", f"  /* USER CODE END TIM{n}_MspPostInit 0 */", ""]
                L += self._af_gpio_block(f"TIM{n}", t["post"])
                L += ["", f"  /* USER CODE BEGIN TIM{n}_MspPostInit 1 */", "", f"  /* USER CODE END TIM{n}_MspPostInit 1 */", "  }"]
                i += 1
            L += ["", "}"]

        for kind, title, arg in kinds:
            ts = [t for t in self.timers if t["first_init"] == kind]
            if not ts:
                continue
            L += ["/**", f"* @brief {title} MSP De-Initialization",
                  "* This function freeze the hardware resources used in this example",
                  f"* @param {arg}: {title} handle pointer", "* @retval None", "*/",
                  f"void HAL_TIM_{kind}_MspDeInit(TIM_HandleTypeDef* {arg})", "{"]
            for i, t in enumerate(ts):
                n = t["n"]
                L += [f"  {'if' if i == 0 else 'else if'}({arg}->Instance==TIM{n})", "  {",
                      f"  /* USER CODE BEGIN TIM{n}_MspDeInit 0 */", "", f"  /* USER CODE END TIM{n}_MspDeInit 0 */",
                      "    /* Peripheral clock disable */", f"    __HAL_RCC_TIM{n}_CLK_DISABLE();"]
                irqs = [v for v in self._tim_irqs(t) if not v.startswith("TIM1_")]   # shared vectors stay on
                if irqs:
                    L += ["", f"    /* TIM{n} interrupt DeInit */"] + [f"    HAL_NVIC_DisableIRQ({v});" for v in irqs]
                L += [f"  /* USER CODE BEGIN TIM{n}_MspDeInit 1 */", "", f"  /* USER CODE END TIM{n}_MspDeInit 1 */", "  }"]
            L += ["", "}", ""]

        if self.uarts:
            L += ["/**", "* @brief UART MSP Initialization",
                  "* This function configures the hardware resources used in this example",
                  "* @param huart: UART handle pointer", "* @retval None", "*/",
                  "void HAL_UART_MspInit(UART_HandleTypeDef* huart)", "{", "  GPIO_InitTypeDef GPIO_InitStruct = {0};"]
            for i, u in enumerate(self.uarts):
                n = u["n"]
                pairs = [(u["pins"][s], f"USART{n}_{s}") for s in ("TX", "RX") if s in u["pins"]]
                pairs.sort(key=lambda pf: PIN_ORDER[pf[0]])
                L += [f"  {'if' if i == 0 else 'else if'}(huart->Instance==USART{n})", "  {",
                      f"  /* USER CODE BEGIN USART{n}_MspInit 0 */", "", f"  /* USER CODE END USART{n}_MspInit 0 */",
                      "    /* Peripheral clock enable */", f"    __HAL_RCC_USART{n}_CLK_ENABLE();", ""]
                if pairs:
                    L += self._af_gpio_block(f"USART{n}", pairs)
                if u["irq"]:
                    L += ["", f"    /* USART{n} interrupt Init */",
                          f"    HAL_NVIC_SetPriority(USART{n}_IRQn, {u['prio']}, 0);", f"    HAL_NVIC_EnableIRQ(USART{n}_IRQn);"]
                L += [f"  /* USER CODE BEGIN USART{n}_MspInit 1 */", "", f"  /* USER CODE END USART{n}_MspInit 1 */", "  }"]
            L += ["", "}", ""]
            L += ["/**", "* @brief UART MSP De-Initialization",
                  "* This function freeze the hardware resources used in this example",
                  "* @param huart: UART handle pointer", "* @retval None", "*/",
                  "void HAL_UART_MspDeInit(UART_HandleTypeDef* huart)", "{"]
            for i, u in enumerate(self.uarts):
                n = u["n"]
                pairs = sorted([(u["pins"][s], f"USART{n}_{s}") for s in ("TX", "RX") if s in u["pins"]],
                               key=lambda pf: PIN_ORDER[pf[0]])
                L += [f"  {'if' if i == 0 else 'else if'}(huart->Instance==USART{n})", "  {",
                      f"  /* USER CODE BEGIN USART{n}_MspDeInit 0 */", "", f"  /* USER CODE END USART{n}_MspDeInit 0 */",
                      "    /* Peripheral clock disable */", f"    __HAL_RCC_USART{n}_CLK_DISABLE();", ""]
                if pairs:
                    L += [f"    /**USART{n} GPIO Configuration"] + [f"    {p:<8}------> {fn}" for p, fn in pairs] + ["    */"]
                    byport = {}
                    for p, _ in pairs:
                        byport.setdefault(p[1], []).append(p)
                    for port, ps in byport.items():
                        L.append(f"    HAL_GPIO_DeInit({self._port_expr(ps)}, {self._pins_expr(ps)});")
                if u["irq"]:
                    L += ["", f"    /* USART{n} interrupt DeInit */", f"    HAL_NVIC_DisableIRQ(USART{n}_IRQn);"]
                L += [f"  /* USER CODE BEGIN USART{n}_MspDeInit 1 */", "", f"  /* USER CODE END USART{n}_MspDeInit 1 */", "  }"]
            L += ["", "}", ""]
        L += ["/* USER CODE BEGIN 1 */", "", "/* USER CODE END 1 */"]
        return "\n".join(L) + "\n"


def generate(config, old_files=None):
    """config: see default_config(). old_files: {name: text} of the previous version (USER CODE is kept).
    Returns {"files": {"main.c", "main.h", "stm32f4xx_hal_msp.c"}, "notes": [...], "errors": [...]}."""
    g = _Gen(config)
    g.build_model()
    files = {"main.c": g.main_c(), "main.h": g.main_h(), "stm32f4xx_hal_msp.c": g.msp_c()}
    if old_files:
        old_by_lower = {k.lower().replace("\\", "/").rsplit("/", 1)[-1]: v for k, v in old_files.items()}
        for name in list(files):
            old = old_by_lower.get(name.lower())
            if old is None:
                continue
            files[name], lost = _merge(old, files[name])
            if lost:
                g.notes.append(f"{name}: USER CODE of sections that no longer exist ({', '.join(lost)}) was kept in a "
                               f"comment at the end of the file - move it where you need it.")
        if "main.c" in old_by_lower:
            files["main.c"] = _fix_start_calls(g, old_by_lower["main.c"], files["main.c"])
    return {"files": files, "notes": g.notes, "errors": g.errors}


_START_RE = re.compile(r"\s*HAL_TIM_\w+?_Start(?:_IT)?\s*\(\s*&\s*(htim\d+)\b[^;]*\)\s*;\s*")


def _fix_start_calls(g, old_main, text):
    """USER CODE 2 is the user's after the first generation. Keep it, but
    - drop HAL_TIM_..._Start(&htimX...) lines of timers that are no longer configured (would not compile),
    - add the start calls of timers that are new in this version."""
    m = re.search(r"(/\* USER CODE BEGIN 2 \*/)(.*?)(/\* USER CODE END 2 \*/)", text, re.S)
    if not m:
        return text
    handles = {t["h"] for t in g.timers}
    old_handles = set(re.findall(r"\bTIM_HandleTypeDef\s+(htim\d+)\s*;", old_main))
    lines = m.group(2).split("\n")
    removed, keep = [], []
    for ln in lines:
        mm = _START_RE.fullmatch(ln)
        if mm and mm.group(1) not in handles:
            removed.append(ln.strip())
            continue
        keep.append(ln)
    flat = re.sub(r"\s", "", m.group(2))
    added = [s for s in g.start_calls if _START_RE.fullmatch(s).group(1) not in old_handles
             and re.sub(r"\s", "", s) not in flat]
    if added:
        if len(keep) < 2:
            keep = ["", "  "]
        keep[-1:-1] = ["  " + s for s in added]
    if removed:
        g.notes.append("Removed from USER CODE 2 (that timer is no longer configured): " + " ".join(removed))
    if added:
        g.notes.append("Added to USER CODE 2 (new timer): " + " ".join(added))
    text = text[:m.start(2)] + "\n".join(keep) + text[m.end(2):]
    # user code that still talks to peripherals that were removed
    declared = set(re.findall(r"\b(?:TIM|UART)_HandleTypeDef\s+(\w+)\s*;", text))
    stale = set()
    for sm in _SEC.finditer(text):
        body = re.sub(r"/\*.*?\*/|//[^\n]*", "", sm.group(2), flags=re.S)
        for h in re.findall(r"\b(htim\d+|huart\d+)\b", body):
            if h not in declared and h != f"htim{TIMEBASE_TIM}":
                stale.add((h, sm.group(1)))
    for h, sec in sorted(stale):
        g.notes.append(f"USER CODE {sec} still uses {h}, but that peripheral is no longer configured - "
                       f"change or delete that code, otherwise it does not compile.")
    if g.rtos:
        for sm in _SEC.finditer(text):
            body = re.sub(r"/\*.*?\*/|//[^\n]*", "", sm.group(2), flags=re.S)
            if re.search(r"\bvoid\s+HAL_TIM_PeriodElapsedCallback\s*\([^;]*\)\s*\{", body):
                g.notes.append(f"USER CODE {sm.group(1)} defines HAL_TIM_PeriodElapsedCallback(), but with FreeRTOS CubeMX "
                               f"generates it (TIM10 time base) - move your code into USER CODE Callback 1 and delete "
                               f"your own function, otherwise it is defined twice.")
    return text
