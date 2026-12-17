"""
Static analysis of pasted STM32CubeMX / HAL code (no compiler needed).
Finds: clock tree, GPIO pins, timers (+ computed periods), FreeRTOS tasks, interrupt callbacks,
and typical student mistakes - each with a line number and a plain-language hint.
"""
import re

ISR_BLOCKING = {
    "HAL_Delay": "HAL_Delay() waits for the tick interrupt - inside an interrupt it blocks forever or for a long time. Set a flag here and do the waiting in main/task code.",
    "osDelay": "osDelay() can only be used in a task, never in an interrupt callback.",
    "vTaskDelay": "vTaskDelay() can only be used in a task, never in an interrupt callback.",
    "xSemaphoreTake": "Use xSemaphoreTakeFromISR() inside an interrupt (or better: only *give* from the ISR).",
    "xSemaphoreGive": "Inside an interrupt use xSemaphoreGiveFromISR(sem, &woken); portYIELD_FROM_ISR(woken);",
    "xQueueSend": "Inside an interrupt use xQueueSendFromISR(...).",
    "xQueueReceive": "Inside an interrupt use xQueueReceiveFromISR(...).",
    "xTaskNotifyGive": "Inside an interrupt use vTaskNotifyGiveFromISR(task, &woken); portYIELD_FROM_ISR(woken);",
    "xTaskNotify": "Inside an interrupt use xTaskNotifyFromISR(...).",
    "osSemaphoreAcquire": "osSemaphoreAcquire() with a timeout can't wait inside an interrupt - only osSemaphoreRelease() is allowed there.",
    "vTaskResume": "Inside an interrupt use xTaskResumeFromISR(task).",
    "printf": "printf() in an interrupt is slow and may block - better to set a flag and print from main/task.",
}
TIM_BUS = {1: 2, 9: 2, 10: 2, 11: 2, 2: 1, 3: 1, 4: 1, 5: 1}


def strip_comments(code):
    """Replace comments with spaces (keeps line numbers and columns)."""
    def rep(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', lambda m: m.group(0) if m.group(0).startswith('"') else rep(m),
                  code, flags=re.S)


def line_of(code, pos):
    return code.count("\n", 0, pos) + 1


def num(expr, default=None):
    expr = (expr or "").strip()
    try:
        return int(eval(re.sub(r"[uUlL]+\b", "", expr), {"__builtins__": {}}))
    except Exception:
        return default


def functions(code):
    """Top-level function definitions: name -> list of (start_pos, body_start, body_end)."""
    out = {}
    for m in re.finditer(r"^[ \t]*(?:static\s+|inline\s+|__weak\s+|__attribute__\(\([^)]*\)\)\s+)*"
                         r"[A-Za-z_][\w \t\*]*?\b([A-Za-z_]\w*)\s*\(([^;{)]*)\)\s*\{", code, re.M):
        name = m.group(1)
        if name in ("if", "for", "while", "switch", "return", "sizeof"):
            continue
        start = m.end() - 1
        depth, i = 0, start
        while i < len(code):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.setdefault(name, []).append((m.start(), start, i))
    return out


def clock_config(code):
    f = {}
    for m in re.finditer(r"\.\s*(OscillatorType|HSEState|HSIState|PLLState|PLLSource|PLLM|PLLN|PLLP|PLLQ|SYSCLKSource|"
                         r"AHBCLKDivider|APB1CLKDivider|APB2CLKDivider)\s*=\s*([^;]+);", code):
        f[m.group(1)] = m.group(2).strip()
    hsi, hse = 16_000_000, 25_000_000
    src = f.get("SYSCLKSource", "RCC_SYSCLKSOURCE_HSI")
    pll_on = "PLL_ON" in f.get("PLLState", "")
    if "PLL" in src:
        base = hse if "HSE" in f.get("PLLSource", "") else hsi
        m_, n_ = num(f.get("PLLM"), 16) or 16, num(f.get("PLLN"), 192) or 192
        p_ = num(re.sub(r"RCC_PLLP_DIV", "", f.get("PLLP", "2")), 2) or 2
        sysclk = base // m_ * n_ // p_
        desc = f"PLL ({'HSE 25 MHz' if base == hse else 'HSI 16 MHz'} / M{m_} × N{n_} / P{p_})"
    elif "HSE" in src:
        sysclk, desc = hse, "HSE crystal 25 MHz"
    else:
        sysclk, desc = hsi, "HSI 16 MHz (internal)"
    div = lambda s, pfx: num(re.sub(pfx, "", s or "1"), 1) or 1
    ahb = div(f.get("AHBCLKDivider"), r"RCC_SYSCLK_DIV")
    a1 = div(f.get("APB1CLKDivider"), r"RCC_HCLK_DIV")
    a2 = div(f.get("APB2CLKDivider"), r"RCC_HCLK_DIV")
    hclk = sysclk // ahb
    p1, p2 = hclk // a1, hclk // a2
    issues = []
    if sysclk > 84_000_000:
        issues.append(f"SYSCLK would be {sysclk/1e6:g} MHz - the STM32F401 maximum is 84 MHz.")
    if p1 > 42_000_000:
        issues.append(f"APB1 would be {p1/1e6:g} MHz - maximum is 42 MHz (use APB1 divider /2).")
    if "PLL" in src and not pll_on:
        issues.append("SYSCLKSource is PLLCLK but PLLState is not RCC_PLL_ON.")
    return {"source": desc, "sysclk": sysclk, "hclk": hclk, "pclk1": p1, "pclk2": p2,
            "tim_apb1": p1 * (1 if a1 == 1 else 2), "tim_apb2": p2 * (1 if a2 == 1 else 2),
            "ahb_div": ahb, "apb1_div": a1, "apb2_div": a2, "issues": issues, "pll_on": pll_on,
            "configured": bool(f)}


def parse_pins(expr):
    pins, labels = [], []
    for part in re.split(r"\|", expr):
        part = part.strip().strip("()")
        m = re.fullmatch(r"GPIO_PIN_(\d+)", part)
        if m:
            pins.append(int(m.group(1)))
        elif part == "GPIO_PIN_All":
            pins += list(range(16))
        elif re.fullmatch(r"\w+_Pin", part):
            labels.append(part[:-4])
    return pins, labels


def gpio_inits(code, labels):
    """Follow 'X.Pin = ...; X.Mode = ...; HAL_GPIO_Init(GPIOx, &X);' sequences."""
    structs, out = {}, []
    tok = re.compile(r"(\w+)\s*\.\s*(Pin|Mode|Pull|Speed|Alternate)\s*=\s*([^;]+);|HAL_GPIO_Init\s*\(\s*([\w]+)\s*,\s*&\s*(\w+)\s*\)")
    for m in tok.finditer(code):
        if m.group(1):
            structs.setdefault(m.group(1), {})[m.group(2)] = m.group(3).strip()
        else:
            port_expr, var = m.group(4), m.group(5)
            s = dict(structs.get(var, {}))
            pins, labs = parse_pins(s.get("Pin", ""))
            pm = re.fullmatch(r"GPIO([A-H])", port_expr)
            port = pm.group(1) if pm else None
            if not port and port_expr.endswith("_GPIO_Port"):
                lab = port_expr[:-10]
                port = labels.get(lab, (None, None))[0]
            for lab in labs:
                lp = labels.get(lab)
                if lp:
                    port = port or lp[0]
                    pins.append(lp[1])
            mode = s.get("Mode", "GPIO_MODE_INPUT")
            out.append({"port": port, "pins": sorted(set(pins)), "mode": mode, "pull": s.get("Pull", "GPIO_NOPULL"),
                        "alternate": s.get("Alternate"), "line": line_of(code, m.start()), "labels": labs})
    return out


def mode_name(mode):
    m = mode.replace("GPIO_MODE_", "")
    return {"OUTPUT_PP": "output", "OUTPUT_OD": "output (open-drain)", "INPUT": "input", "ANALOG": "analog",
            "AF_PP": "alternate", "AF_OD": "alternate (OD)"}.get(m, "interrupt " + m.replace("IT_", "").lower()
                                                                     if m.startswith("IT_") else m.lower())


def timers(code, clocks):
    out = {}
    for m in re.finditer(r"\bTIM_HandleTypeDef\s+(\w+)\s*;", code):
        out[m.group(1)] = {"handle": m.group(1), "line": line_of(code, m.start())}
    for h, t in out.items():
        g = lambda field: (re.search(rf"\b{h}\s*\.\s*Init\s*\.\s*{field}\s*=\s*([^;]+);", code) or [None, None])[1]
        inst = re.search(rf"\b{h}\s*\.\s*Instance\s*=\s*TIM(\d+)\s*;", code)
        t["instance"] = int(inst.group(1)) if inst else None
        t["prescaler"], t["period"] = num(g("Prescaler")), num(g("Period"))
        t["inits"] = sorted(set(re.findall(rf"HAL_TIM_(Base|PWM|OC|IC|OnePulse|Encoder)_Init\s*\(\s*&\s*{h}\s*\)", code)))
        t["channels"] = []
        for cm in re.finditer(rf"HAL_TIM_(PWM|OC|IC)_ConfigChannel\s*\(\s*&\s*{h}\s*,\s*&\s*(\w+)\s*,\s*TIM_CHANNEL_(\d)\s*\)", code):
            before = code[:cm.start()]
            pulse = re.findall(rf"\b{cm.group(2)}\s*\.\s*Pulse\s*=\s*([^;]+);", before)
            ocm = re.findall(rf"\b{cm.group(2)}\s*\.\s*OCMode\s*=\s*(\w+)\s*;", before)
            t["channels"].append({"ch": int(cm.group(3)), "kind": cm.group(1), "pulse": num(pulse[-1]) if pulse else None,
                                  "ocmode": ocm[-1] if ocm else None})
        t["starts"] = [(s, (ch or "")) for s, ch in re.findall(
            rf"HAL_TIM_(\w+?_Start(?:_IT|_DMA)?)\s*\(\s*&\s*{h}\s*(?:,\s*TIM_CHANNEL_(\d))?", code)]
        n = t["instance"]
        if n and t["prescaler"] is not None and t["period"] is not None:
            clk = clocks["tim_apb2"] if TIM_BUS.get(n) == 2 else clocks["tim_apb1"]
            tick = clk / (t["prescaler"] + 1)
            t.update(clock=clk, tick_hz=tick, update_hz=tick / (t["period"] + 1), period_s=(t["period"] + 1) / tick)
            for ch in t["channels"]:
                if ch["pulse"] is not None:
                    ch["duty"] = round(min(ch["pulse"], t["period"] + 1) / (t["period"] + 1) * 100, 1)
    return out


def rtos(code):
    api = None
    if re.search(r"\bosThreadNew\b|osThreadAttr_t|osKernelStart\b.*\n", code) and not re.search(r"osThreadDef\b|osThreadCreate\b", code):
        api = "cmsis_v2"
    if re.search(r"osThreadDef\b|osThreadCreate\b", code):
        api = "cmsis_v1"
    if not api and re.search(r"\bxTaskCreate(Static)?\b|vTaskStartScheduler\b", code):
        api = "native"
    if not api and re.search(r'#\s*include\s*"(cmsis_os2?|FreeRTOS)\.h"', code):
        api = "cmsis_v2"
    tasks = []
    for m in re.finditer(r"osThreadNew\s*\(\s*(\w+)\s*,[^,]*,\s*&?\s*(\w+)\s*\)", code):
        attr = re.search(rf"\b{m.group(2)}\s*=\s*\{{(.*?)\}};", code, re.S)
        name = prio = stack = None
        if attr:
            nm = re.search(r'\.name\s*=\s*"([^"]*)"', attr.group(1)); name = nm.group(1) if nm else None
            pr = re.search(r"\.priority\s*=\s*\(?\s*(?:osPriority_t\s*\)\s*)?(\w+)", attr.group(1)); prio = pr.group(1) if pr else None
            st = re.search(r"\.stack_size\s*=\s*([^,\n]+)", attr.group(1)); stack = num(st.group(1)) if st else None
        tasks.append({"func": m.group(1), "name": name or m.group(1), "priority": prio, "stack_bytes": stack,
                      "line": line_of(code, m.start()), "api": "osThreadNew"})
    for m in re.finditer(r"xTaskCreate\s*\(\s*(\w+)\s*,\s*\"([^\"]*)\"\s*,\s*([^,]+),\s*([^,]+),\s*([^,]+),\s*([^)]+)\)", code):
        tasks.append({"func": m.group(1), "name": m.group(2), "priority": m.group(5).strip(),
                      "stack_bytes": (num(m.group(3)) or 0) * 4 or None, "handle": m.group(6).strip().lstrip("&").strip(),
                      "line": line_of(code, m.start()), "api": "xTaskCreate"})
    for m in re.finditer(r"osThreadDef\s*\(\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*[^,]+,\s*([^)]+)\)", code):
        tasks.append({"func": m.group(2), "name": m.group(1), "priority": m.group(3), "stack_bytes": (num(m.group(4)) or 0) * 4 or None,
                      "line": line_of(code, m.start()), "api": "osThreadDef"})
    objs = []
    for kind, pat in [("semaphore", r"(\w+)\s*=\s*(xSemaphoreCreate\w+|osSemaphoreNew)\s*\("),
                      ("mutex", r"(\w+)\s*=\s*(xSemaphoreCreateMutex|osMutexNew)\s*\("),
                      ("queue", r"(\w+)\s*=\s*(xQueueCreate|osMessageQueueNew)\s*\("),
                      ("software timer", r"(\w+)\s*=\s*(xTimerCreate|osTimerNew)\s*\(")]:
        for m in re.finditer(pat, code):
            if kind == "semaphore" and "Mutex" in m.group(2):
                continue
            objs.append({"kind": kind, "name": m.group(1), "line": line_of(code, m.start())})
    return {"api": api, "tasks": tasks, "objects": objs}


def label_defines(text):
    """main.h style label defines: LED_Pin GPIO_PIN_13 / LED_GPIO_Port GPIOC."""
    pins, ports = {}, {}
    for m in re.finditer(r"#\s*define\s+(\w+)_Pin\s+GPIO_PIN_(\d+)", text):
        pins[m.group(1)] = int(m.group(2))
    for m in re.finditer(r"#\s*define\s+(\w+)_GPIO_Port\s+GPIO([A-H])", text):
        ports[m.group(1)] = m.group(2)
    return {k: (ports.get(k), v) for k, v in pins.items()}


def analyze(files, label_map=None):
    """files: {filename: text}. label_map: {LABEL: 'PC13'} chosen by the user for labels without main.h."""
    main_name = "main.c" if "main.c" in files else next((n for n in files if n.endswith(".c")), None)
    raw = "\n".join(t for n, t in files.items() if n.endswith(".c"))
    main_raw = files.get(main_name, "") if main_name else ""
    code = strip_comments(main_raw)
    allcode = strip_comments(raw)
    issues = []

    # ---- labels (CubeMX user labels live in main.h, which students often don't paste)
    defined = {}
    for n, t in files.items():
        defined.update(label_defines(t))
    used = sorted(set(re.findall(r"\b(\w+)_Pin\b", allcode)) | set(re.findall(r"\b(\w+)_GPIO_Port\b", allcode)))
    used = [u for u in used if u not in ("GPIO",)]
    missing_labels = [u for u in used if u not in defined]
    label_map = dict(label_map or {})
    labels = dict(defined)
    for lab in missing_labels:
        pin = label_map.get(lab)
        if pin and re.fullmatch(r"P[A-H]\d{1,2}", pin):
            labels[lab] = (pin[1], int(pin[2:]))

    clocks = clock_config(allcode)
    for msg in clocks["issues"]:
        issues.append({"sev": "error", "line": None, "msg": msg, "hint": "Fix the clock settings (in CubeMX: Clock Configuration tab)."})
    gpios = gpio_inits(allcode, labels)
    tims = timers(allcode, clocks)
    rt = rtos(allcode)
    funcs = functions(code)
    allfuncs = functions(allcode)

    # ---- pins summary (what the pinout should show before running)
    pins = {}
    for g in gpios:
        if not g["port"]:
            continue
        for p in g["pins"]:
            key = f"{g['port']}{p}"
            pins[key] = {"mode": mode_name(g["mode"]), "pull": g["pull"].replace("GPIO_", "").lower(), "line": g["line"],
                         "label": next((l for l, v in labels.items() if v == (g["port"], p)), None),
                         "af": g["alternate"]}
    writes = {}
    for m in re.finditer(r"HAL_GPIO_(WritePin|TogglePin)\s*\(\s*(\w+)\s*,\s*([^,)]+)", allcode):
        pm = re.fullmatch(r"GPIO([A-H])", m.group(2))
        port = pm.group(1) if pm else labels.get(m.group(2)[:-10], (None,))[0] if m.group(2).endswith("_GPIO_Port") else None
        ps, labs = parse_pins(m.group(3))
        ps += [labels[l][1] for l in labs if l in labels]
        for p in ps:
            if port:
                writes.setdefault(f"{port}{p}", []).append(line_of(allcode, m.start()))

    # ---- lint: structural problems
    for m in re.finditer(r"^[ \t]*(?:static\s+)?(?:void|int|uint\d+_t|int\d+_t|char|float|double|HAL_StatusTypeDef|bool)\s+\**(\w+)\s*\(([^;{}()]*)\)\s*(?=[^\s;{])",
                         code, re.M):
        if m.group(1) in ("if", "while", "for", "switch"):
            continue
        ln = line_of(code, m.start())
        issues.append({"sev": "error", "line": ln, "msg": f"Line {ln}: `{m.group(1)}(...)` has no body - there is no {{ ... }} and no ';' after it.",
                       "hint": "A function line was started but not finished (often a leftover from copy-paste in a USER CODE section). "
                               "Delete that line, or give it a body { ... }."})
    for name, defs in funcs.items():
        if len(defs) > 1:
            lns = [line_of(code, d[0]) for d in defs]
            issues.append({"sev": "error", "line": lns[1], "msg": f"`{name}()` is defined {len(defs)} times (lines {', '.join(map(str, lns))}).",
                           "hint": "A function can only exist once. Merge the code into one of them and delete the other."})
    # defined-but-never-called MX init functions
    for name in funcs:
        if re.fullmatch(r"MX_\w+_Init", name) and not re.search(rf"\b{name}\s*\(\s*\)\s*;", code):
            issues.append({"sev": "warn", "line": line_of(code, funcs[name][0][0]), "msg": f"`{name}()` is never called.",
                           "hint": f"Call {name}(); in main() before using that peripheral."})
    # GPIO port clocks
    enabled = set(re.findall(r"__HAL_RCC_GPIO([A-H])_CLK_ENABLE", allcode)) | set(re.findall(r"RCC_AHB1ENR_GPIO([A-H])EN", allcode))
    for g in gpios:
        if g["port"] and g["port"] not in enabled:
            issues.append({"sev": "error", "line": g["line"], "msg": f"GPIO{g['port']} is used but its clock is never enabled.",
                           "hint": f"Add __HAL_RCC_GPIO{g['port']}_CLK_ENABLE(); before HAL_GPIO_Init(GPIO{g['port']}, ...)."})
    # writes to pins never configured as output
    for key, lns in writes.items():
        if key not in pins and key not in ("C13",):
            issues.append({"sev": "warn", "line": lns[0], "msg": f"P{key} is written/toggled but never configured with HAL_GPIO_Init.",
                           "hint": f"Configure P{key} as GPIO_MODE_OUTPUT_PP first, otherwise nothing happens on the pin."})
        elif key in pins and not pins[key]["mode"].startswith("output"):
            issues.append({"sev": "warn", "line": lns[0], "msg": f"P{key} is written but it is configured as {pins[key]['mode']}.",
                           "hint": "Only output pins can be written."})
    # timers
    has_period_cb = "HAL_TIM_PeriodElapsedCallback" in allfuncs
    for h, t in tims.items():
        if t["instance"] is None:
            continue
        started_it = [s for s, _ in t["starts"] if s.endswith("_IT")]
        if not t["starts"]:
            issues.append({"sev": "warn", "line": t["line"], "msg": f"TIM{t['instance']} ({h}) is initialised but never started.",
                           "hint": f"Call HAL_TIM_Base_Start_IT(&{h}); (interrupt) or HAL_TIM_PWM_Start(&{h}, TIM_CHANNEL_x); (PWM)."})
        if any(s == "Base_Start_IT" for s, _ in t["starts"]) and not has_period_cb:
            issues.append({"sev": "warn", "line": t["line"], "msg": f"TIM{t['instance']} interrupt is started but HAL_TIM_PeriodElapsedCallback() is missing.",
                           "hint": "Write void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim) { if (htim->Instance == TIM"
                                   f"{t['instance']}) {{ ... }} }}"})
        for ch in t["channels"]:
            if ch["kind"] == "PWM" and not any(s.startswith("PWM_Start") and c == str(ch["ch"]) for s, c in t["starts"]):
                issues.append({"sev": "warn", "line": t["line"], "msg": f"TIM{t['instance']} channel {ch['ch']} is configured for PWM but never started.",
                               "hint": f"Call HAL_TIM_PWM_Start(&{h}, TIM_CHANNEL_{ch['ch']});"})
        if t.get("update_hz") and t["update_hz"] > 100000 and started_it:
            issues.append({"sev": "warn", "line": t["line"], "msg": f"TIM{t['instance']} interrupts {t['update_hz']:.0f} times per second - that will freeze the CPU.",
                           "hint": "Increase Prescaler/Period."})
    # interrupt callbacks doing blocking things
    for name, defs in allfuncs.items():
        if not (name.endswith("Callback") or name.endswith("_IRQHandler")):
            continue
        for (_, b0, b1) in defs:
            body = allcode[b0:b1]
            for call, hint in ISR_BLOCKING.items():
                for cm in re.finditer(rf"\b{call}\s*\(", body):
                    issues.append({"sev": "error" if call in ("osDelay", "vTaskDelay", "HAL_Delay") else "warn",
                                   "line": line_of(allcode, b0 + cm.start()),
                                   "msg": f"`{call}()` is called inside the interrupt callback {name}().", "hint": hint})
    # RTOS checks
    if rt["api"]:
        start = re.search(r"\b(osKernelStart|vTaskStartScheduler)\s*\(\s*\)\s*;", code)
        if not start:
            issues.append({"sev": "warn", "line": None, "msg": "FreeRTOS is used but the scheduler is never started.",
                           "hint": "Call osKernelStart(); (or vTaskStartScheduler();) at the end of main()."})
        else:
            after = code[start.end():]
            tail = re.search(r"\b(xTaskCreate|osThreadNew|HAL_TIM_\w+_Start\w*|HAL_GPIO_\w+)\s*\(", after.split("while")[0] if "while" in after else after)
            if tail and "}" not in after[:tail.start()].replace(" ", "")[:1]:
                issues.append({"sev": "warn", "line": line_of(code, start.end() + tail.start()),
                               "msg": f"`{tail.group(1)}()` comes after {start.group(1)}() - that line never runs.",
                               "hint": "osKernelStart() never returns. Move this before it."})
        for t in rt["tasks"]:
            f = allfuncs.get(t["func"])
            if not f:
                issues.append({"sev": "error", "line": t["line"], "msg": f"Task function `{t['func']}` is created but never written.",
                               "hint": f"Add: void {t['func']}(void *argument) {{ for(;;) {{ ... }} }}"})
                continue
            body = allcode[f[0][1]:f[0][2]]
            if not re.search(r"for\s*\(\s*;\s*;\s*\)|while\s*\(\s*(1|true)\s*\)", body) and "vTaskDelete" not in body and "osThreadExit" not in body:
                issues.append({"sev": "error", "line": line_of(allcode, f[0][0]), "msg": f"Task `{t['func']}` has no endless loop - a FreeRTOS task must never return.",
                               "hint": "Wrap the task body in for(;;) { ... } or end it with vTaskDelete(NULL);"})
            if re.search(r"\bHAL_Delay\s*\(", body):
                issues.append({"sev": "warn", "line": line_of(allcode, f[0][0]), "msg": f"Task `{t['func']}` uses HAL_Delay().",
                               "hint": "In FreeRTOS tasks use osDelay()/vTaskDelay() so other tasks can run meanwhile."})
        rtos_isr_api = re.compile(r"\b(\w+FromISR|osSemaphoreRelease|osMessageQueuePut|osThreadFlagsSet|osEventFlagsSet|portYIELD_FROM_ISR|portEND_SWITCHING_ISR)\s*\(")
        cat_cb = {"EXTI": r"HAL_GPIO_EXTI_\w*Callback", "TIM": r"HAL_TIM_\w+Callback", "USART": r"HAL_UART_\w+Callback", "ADC": r"HAL_ADC_\w+Callback"}
        aliases = {m.group(1): m.group(2)[:-5] for m in re.finditer(r"#\s*define\s+(\w+)\s+(\w+_IRQn)\b", "\n".join(files.values()))}
        for pm in re.finditer(r"HAL_NVIC_SetPriority\s*\(\s*(\w+?)\s*,\s*(\d+)", allcode):
            irq, prio = pm.group(1), int(pm.group(2))
            irq = aliases.get(irq, irq)
            if not irq.endswith("_IRQn"):
                continue
            irq = irq[:-5]
            if prio >= 5:
                continue
            bodies = [allcode[d[1]:d[2]] for n, ds in allfuncs.items() for d in ds if n == irq + "_IRQHandler"]
            for cat, cbre in cat_cb.items():
                if irq.startswith(cat) or (cat == "TIM" and re.match(r"TIM\d", irq)):
                    bodies += [allcode[d[1]:d[2]] for n, ds in allfuncs.items() if re.fullmatch(cbre, n) for d in ds]
            if any(rtos_isr_api.search(b) for b in bodies):
                issues.append({"sev": "error", "line": line_of(allcode, pm.start()),
                               "msg": f"{irq} interrupt has priority {prio}, but its callback uses FreeRTOS functions.",
                               "hint": "With FreeRTOS, interrupts that call FreeRTOS (…FromISR, osSemaphoreRelease, osMessageQueuePut) need priority 5..15: "
                                       f"HAL_NVIC_SetPriority({irq}_IRQn, 5, 0);  (CubeMX: NVIC tab, tick 'Uses FreeRTOS functions'). Otherwise FreeRTOS stops the program."})
        created = {t.get("handle") for t in rt["tasks"]} | set(re.findall(r"osThreadNew[^;]*;", allcode))
        for m in re.finditer(r"(?:vTaskNotifyGiveFromISR|xTaskNotifyFromISR|xTaskNotifyGive|xTaskNotify|vTaskResume|xTaskResumeFromISR)\s*\(\s*(\w+)\s*(?=[,)])", allcode):
            hnd = m.group(1)
            if hnd != "NULL" and not re.search(rf"&\s*{hnd}\b|\b{hnd}\s*=\s*(osThreadNew|xTaskGetHandle)", allcode):
                issues.append({"sev": "error", "line": line_of(allcode, m.start()), "msg": f"Task handle `{hnd}` is used but never filled in.",
                               "hint": f"Pass &{hnd} as the last argument of xTaskCreate(...) (or {hnd} = osThreadNew(...);)."})
    # dedupe
    seen, uniq = set(), []
    for i in issues:
        k = (i["line"], i["msg"])
        if k not in seen:
            seen.add(k); uniq.append(i)
    callbacks = sorted(n for n in allfuncs if n.startswith("HAL_") and n.endswith("Callback"))
    return {"main": main_name, "clocks": clocks, "gpio": gpios, "pins": pins, "timers": tims, "rtos": rt,
            "labels_missing": missing_labels, "labels": {k: f"P{v[0]}{v[1]}" for k, v in labels.items() if v[0]},
            "issues": uniq, "callbacks": callbacks,
            "uarts": sorted(set(re.findall(r"\bUART_HandleTypeDef\s+(\w+)\s*;", allcode))),
            "handles": {k: sorted(set(re.findall(rf"\b{k}_HandleTypeDef\s+(\w+)\s*;", allcode))) for k in ("TIM", "UART", "ADC", "I2C", "SPI")},
            "timebase": timebase(allcode)}


def timebase(code):
    """CubeMX with FreeRTOS uses a TIM as HAL time base: '... Instance == TIM10) { HAL_IncTick(); }'."""
    m = re.search(r"Instance\s*==\s*TIM(\d+)\s*\)\s*\{?\s*HAL_IncTick\s*\(", code)
    return int(m.group(1)) if m else None
