"""
Tests for sim/projgen.py (the project configurator's CubeMX-style code generator).

    python -m unittest tests.test_projgen -v        (or: python tests/test_projgen.py)

Every tests/projgen_cases/*.json case is generated, gets a little USER CODE, is regenerated through the
merge (must give the same files back), and is then built + run in the emulator with sim.headless
(2 runs at a time). Emulator tests are skipped when the ARM compiler or Renode is missing.
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sim import projgen as P  # noqa: E402

CASES_DIR = os.path.join(ROOT, "tests", "projgen_cases")
CRASH_FUNCS = {"Error_Handler", "Default_Handler", "HardFault_Handler", "MemManage_Handler", "BusFault_Handler",
               "UsageFault_Handler", "NMI_Handler", "vApplicationStackOverflowHook"}


def load_cases():
    out = {}
    for f in sorted(glob.glob(os.path.join(CASES_DIR, "*.json"))):
        with open(f, encoding="utf-8") as fh:
            out[os.path.basename(f)[:-5]] = json.load(fh)
    return out


def set_section(text, name, lines, at="end"):
    """Put code into a USER CODE section. at: 'end' (before END marker), 'start' (after BEGIN), 'replace'."""
    pat = re.compile(r"(?P<bind>[ \t]*)/\* USER CODE BEGIN " + re.escape(name) + r" \*/(?P<body>.*?)"
                     r"(?P<eind>[ \t]*)/\* USER CODE END " + re.escape(name) + r" \*/", re.S)
    m = pat.search(text)
    if not m:
        raise AssertionError(f"USER CODE section '{name}' not found")
    body, bind, eind = m.group("body"), m.group("bind"), m.group("eind")
    if at == "replace":
        new = "\n" + "".join(eind + ln + "\n" for ln in lines)
    elif at == "start":
        new = "\n" + "\n".join(bind + ln for ln in lines) + body
    else:
        new = body + "".join(eind + ln + "\n" for ln in lines)
    return text[:m.start("body")] + new + text[m.end("body"):]


def section(text, name):
    m = re.search(r"/\* USER CODE BEGIN " + re.escape(name) + r" \*/(.*?)/\* USER CODE END " + re.escape(name) + r" \*/",
                  text, re.S)
    return m.group(1) if m else None


def add_user_code(files, user_code):
    files = dict(files)
    for fname, edits in (user_code or {}).items():
        for e in edits:
            files[fname] = set_section(files[fname], e["section"], e["code"], e.get("at", "end"))
    return files


def emulator_available():
    try:
        from sim.build import find_gcc
        import emu
        return bool(find_gcc()) and bool(emu.find_tool(emu.RENODE_CANDIDATES))
    except Exception:
        return False


def run_headless(files, seconds, extra=()):
    d = tempfile.mkdtemp(prefix="projgen_")
    try:
        paths = []
        for n, t in files.items():
            p = os.path.join(d, n)
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(t)
            paths.append(p)
        r = subprocess.run([sys.executable, "-m", "sim.headless", *paths, "--seconds", str(seconds), "--json", *extra],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=720)
        try:
            result = json.loads(r.stdout)
        except ValueError:
            return {"crash": (r.stdout + r.stderr)[-3000:]}
        if r.returncode or result.get("renode_error"):
            reason = result.get("renode_error", f"Headless run exited with code {r.returncode}.")
            return {"crash": reason + "\n" + result.get("renode_log", r.stderr)[-3000:]}
        return result
    finally:
        shutil.rmtree(d, ignore_errors=True)


def duty(trace, t0=50.0):
    """Percentage of time a pin is HIGH between t0 and the last edge (trace = [[ms, level], ...])."""
    pts = [p for p in trace if p[0] >= t0]
    if len(pts) < 3:
        return None
    high = sum(b[0] - a[0] for a, b in zip(pts, pts[1:]) if a[1])
    return 100.0 * high / (pts[-1][0] - pts[0][0])


# ----------------------------------------------------------------------------------------------
# merge scenario (also built in the emulator)
# ----------------------------------------------------------------------------------------------
MERGE_A = {
    "pins": {"PC13": {"mode": "output", "label": "LED", "level": 1}},
    "timers": {"TIM2": {"mode": "base", "prescaler": 15999, "period": 99, "interrupt": True}},
    "freertos": {"enabled": True,
                 "tasks": [{"name": "defaultTask", "entry": "StartDefaultTask"},
                           {"name": "myTask02", "entry": "StartTask02"}]},
}


def merge_b_config():
    b = json.loads(json.dumps(MERGE_A))
    del b["timers"]["TIM2"]                                            # TIM2 removed
    b["timers"]["TIM3"] = {"mode": "base", "prescaler": 15999, "period": 99, "interrupt": True}   # TIM3 added
    b["freertos"]["tasks"][1] = {"name": "blinkTask", "entry": "StartBlink"}                    # task renamed
    b["pins"]["PB5"] = {"mode": "output", "label": "LED2"}                                       # new pin
    return b


MERGE_USER = {
    "main.c": [
        {"section": "Includes", "code": ["#include <string.h>"]},
        {"section": "PV", "code": ["volatile uint32_t tim_ticks = 0;"]},
        {"section": "5", "at": "replace", "code": ["for(;;)", "{", "  HAL_GPIO_TogglePin(LED_GPIO_Port, LED_Pin);",
                                                    "  osDelay(50); /* user default task */", "}"]},
        {"section": "StartTask02", "at": "replace", "code": ["for(;;)", "{", "  osDelay(500); /* user task 2 */", "}"]},
        {"section": "TIM2_Init 2", "code": ["/* user TIM2 init */"]},
        {"section": "Callback 1", "code": ["if (htim->Instance == TIM2 || htim->Instance == TIM3) { tim_ticks++; }"]},
        {"section": "4", "code": ["uint32_t user_helper(void) { return tim_ticks; }"]},
    ],
    "main.h": [{"section": "EFP", "code": ["uint32_t user_helper(void);"]}],
    "stm32f4xx_hal_msp.c": [{"section": "TIM2_MspInit 1", "code": ["/* user msp tim2 */"]},
                            {"section": "MspInit 1", "code": ["/* user msp global */"]}],
}


def merge_scenario():
    a = P.generate(MERGE_A)
    old = add_user_code(a["files"], MERGE_USER)
    same = P.generate(MERGE_A, old_files=old)
    b = P.generate(merge_b_config(), old_files=old)
    b2 = P.generate(merge_b_config(), old_files=b["files"])            # regenerate again: nothing may get lost
    c_cfg = merge_b_config()
    c_cfg["freertos"]["tasks"][1] = {"name": "myTask02", "entry": "StartTask02"}   # rename back
    c = P.generate(c_cfg, old_files=b2["files"])
    return {"a": a, "old": old, "same": same, "b": b, "b2": b2, "c": c}


# ----------------------------------------------------------------------------------------------
class GeneratorCases(unittest.TestCase):
    """Text-level checks of every case (no emulator)."""

    def test_cases(self):
        for name, case in load_cases().items():
            with self.subTest(case=name):
                r = P.generate(case["config"])
                exp = case.get("expect", {})
                if exp.get("errors") == []:
                    self.assertEqual(r["errors"], [], f"{name}: unexpected errors")
                for sub in exp.get("errors") or []:
                    self.assertTrue(any(sub in e for e in r["errors"]), f"{name}: no error containing '{sub}': {r['errors']}")
                for sub in exp.get("notes", []):
                    self.assertTrue(any(sub in n for n in r["notes"]), f"{name}: no note containing '{sub}': {r['notes']}")
                for fname, subs in exp.get("text", {}).items():
                    for sub in subs:
                        self.assertIn(sub, r["files"][fname], f"{name}: {fname} lacks '{sub}'")
                # regenerating with the user's code must give exactly the user's files back
                old = add_user_code(r["files"], case.get("user_code"))
                again = P.generate(case["config"], old_files=old)
                self.assertEqual(again["files"], old, f"{name}: regenerate with same config changed the files")

    def test_cubemx_structure(self):
        r = P.generate(load_cases()["freertos_full"]["config"])["files"]
        names = re.findall(r"/\* USER CODE BEGIN ([^*\n]+?) \*/", r["main.c"])
        for sec in ["Header", "Includes", "PTD", "PD", "PM", "PV", "PFP", "0", "1", "Init", "SysInit", "2", "RTOS_MUTEX",
                    "RTOS_SEMAPHORES", "RTOS_TIMERS", "RTOS_QUEUES", "RTOS_THREADS", "RTOS_EVENTS", "WHILE", "3",
                    "TIM3_Init 0", "TIM3_Init 1", "TIM3_Init 2", "MX_GPIO_Init_1", "MX_GPIO_Init_2", "4",
                    "Header_StartDefaultTask", "5", "Header_StartTask02", "StartTask02", "Callback 0", "Callback 1",
                    "Error_Handler_Debug", "6"]:
            self.assertIn(sec, names)
        self.assertEqual(len(names), len(set(names)), "duplicate USER CODE section names")
        # order of the main blocks like CubeMX
        order = [names.index(s) for s in ["Includes", "PV", "2", "RTOS_MUTEX", "RTOS_THREADS", "WHILE", "3", "TIM3_Init 0",
                                           "MX_GPIO_Init_1", "4", "5", "StartTask02", "Callback 0", "Error_Handler_Debug", "6"]]
        self.assertEqual(order, sorted(order))
        for f in ("main.h", "stm32f4xx_hal_msp.c"):
            ns = re.findall(r"/\* USER CODE BEGIN ([^*\n]+?) \*/", r[f])
            self.assertEqual(ns.count("Header"), 1)
            self.assertEqual(len(ns), len(set(ns)))
        self.assertTrue(all(x in re.findall(r"/\* USER CODE BEGIN ([^*\n]+?) \*/", r["main.h"])
                            for x in ["Includes", "ET", "EC", "EM", "EFP", "Private defines"]))

    def test_default_config(self):
        r = P.generate(P.default_config())
        self.assertEqual(r["errors"], [])
        self.assertIn("RCC_SYSCLKSOURCE_HSI", r["files"]["main.c"])
        self.assertNotIn("cmsis_os.h", r["files"]["main.c"])


class ValidationTests(unittest.TestCase):
    def errs(self, cfg):
        return P.generate(cfg)["errors"]

    def has(self, cfg, *subs):
        e = self.errs(cfg)
        for s in subs:
            self.assertTrue(any(s in x for x in e), f"no error with '{s}' in {e}")
        return e

    def test_clock_limits(self):
        self.has({"clock": {"sysclk_source": "PLL", "pll_source": "HSI", "pllm": 4, "plln": 100, "pllp": 2}},
                 "PLL input", "between 0.95 and 2.1 MHz")
        self.has({"clock": {"sysclk_source": "PLL", "pll_source": "HSE", "pllm": 25, "plln": 80, "pllp": 2}},
                 "VCO output", "between 100 and 432 MHz")
        self.has({"clock": {"sysclk_source": "PLL", "pll_source": "HSE", "pllm": 25, "plln": 336, "pllp": 4, "apb1": 1}},
                 "APB1 = 84 MHz")
        self.assertEqual(self.errs({"clock": {"sysclk_source": "PLL", "pll_source": "HSE", "pllm": 25, "plln": 336,
                                              "pllp": 4, "apb1": 2}}), [])
        self.has({"clock": {"ahb": 3}}, "AHB prescaler")

    def test_flash_latency(self):
        for clk, ws in ((dict(sysclk_source="HSE"), 0),
                        (dict(sysclk_source="PLL", pll_source="HSI", pllm=16, plln=192, pllp=4), 1),   # 48 MHz
                        (dict(sysclk_source="PLL", pll_source="HSI", pllm=16, plln=336, pllp=4, apb1=2), 2)):
            self.assertIn(f"FLASH_LATENCY_{ws})", P.generate({"clock": clk})["files"]["main.c"])

    def test_pin_errors(self):
        self.has({"pins": {"PA13": {"mode": "output"}}}, "PA13 is reserved")
        self.assertEqual(self.errs({"debug_swd": False, "pins": {"PA13": {"mode": "output"}}}), [])
        self.has({"clock": {"sysclk_source": "HSE"}, "pins": {"PH0": {"mode": "output"}}}, "PH0 is reserved")
        self.has({"pins": {"PB11": {"mode": "output"}}}, "PB11")
        self.has({"pins": {"PA5": {"mode": "af", "af": "TIM3_CH1"}}}, "PA5 can not be TIM3_CH1", "PA6, PB4")
        self.has({"pins": {"PA0": {"mode": "exti_rising"}, "PB0": {"mode": "exti_falling"}}}, "EXTI line 0")
        self.has({"pins": {"PA1": {"mode": "output", "label": "LED"}, "PA2": {"mode": "output", "label": "LED"}}},
                 "Label 'LED'")
        self.has({"pins": {"PA1": {"mode": "output", "label": "my led"}}}, "not a valid C name")
        self.has({"pins": {"PA6": {"mode": "af", "af": "TIM3_CH1"}}}, "TIM3 is not configured")

    def test_peripheral_errors(self):
        self.has({"freertos": {"enabled": True}, "timers": {"TIM10": {"prescaler": 1, "period": 10}}}, "TIM10 is the HAL time base")
        self.assertEqual(self.errs({"timers": {"TIM10": {"prescaler": 1599, "period": 999}}}), [])
        self.has({"timers": {"TIM3": {"prescaler": 0, "period": 70000}}}, "Period")
        self.has({"timers": {"TIM3": {"mode": "pwm", "prescaler": 15, "period": 999, "channels": {"1": {}}}},
                  "pins": {"PA6": {"mode": "af", "af": "TIM3_CH1"}, "PB4": {"mode": "af", "af": "TIM3_CH1"}}},
                 "TIM3_CH1 is assigned to PA6 and PB4")
        self.has({"uarts": {"USART3": {}}}, "USART3")
        self.has({"uarts": {"USART2": {}}, "pins": {"PA2": {"mode": "output"}}}, "USART2_TX needs a pin")
        self.has({"pins": {"PA9": {"mode": "af", "af": "USART1_TX"}}}, "USART1 is not enabled")

    def test_default_pins_and_alternatives(self):
        r = P.generate({"uarts": {"USART1": {}}, "pins": {"PA9": {"mode": "output"}, "PA10": {"mode": "output"}}})
        self.assertEqual(r["errors"], [])
        self.assertIn("PB6     ------> USART1_TX", r["files"]["stm32f4xx_hal_msp.c"])
        self.assertIn("PB7     ------> USART1_RX", r["files"]["stm32f4xx_hal_msp.c"])
        r = P.generate({"timers": {"TIM1": {"mode": "pwm", "prescaler": 0, "period": 999, "channels": {"1": {"pulse": 10}}}}})
        msp, main = r["files"]["stm32f4xx_hal_msp.c"], r["files"]["main.c"]
        self.assertIn("GPIO_AF1_TIM1", msp)
        self.assertIn("HAL_TIMEx_ConfigBreakDeadTime(&htim1, &sBreakDeadTimeConfig)", main)
        self.assertIn("htim1.Init.RepetitionCounter = 0;", main)
        r = P.generate({"uarts": {"USART6": {"baud": 9600}}})
        self.assertEqual(r["errors"], [])
        self.assertIn("GPIO_InitStruct.Alternate = GPIO_AF8_USART6;", r["files"]["stm32f4xx_hal_msp.c"])
        self.assertIn("PA11    ------> USART6_TX", r["files"]["stm32f4xx_hal_msp.c"])
        self.assertTrue(any("no USART6 model" in n for n in r["notes"]))

    def test_rtos_priorities(self):
        r = P.generate({"freertos": {"enabled": True}, "pins": {"PA0": {"mode": "exti_falling"}},
                        "timers": {"TIM3": {"prescaler": 1599, "period": 999, "interrupt": True}}})
        self.assertIn("HAL_NVIC_SetPriority(EXTI0_IRQn, 5, 0);", r["files"]["main.c"])
        self.assertIn("HAL_NVIC_SetPriority(TIM3_IRQn, 5, 0);", r["files"]["stm32f4xx_hal_msp.c"])
        r = P.generate({"freertos": {"enabled": True}, "pins": {"PA0": {"mode": "exti_falling", "priority": 0}}})
        self.assertTrue(any("PA0 EXTI priority is 0" in n for n in r["notes"]))


class MergeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = merge_scenario()

    def test_merge_user_code_basic(self):
        old = "/* USER CODE BEGIN 1 */\nint x;\n/* USER CODE END 1 */\n/* USER CODE BEGIN gone */\nint y; /* c */\n/* USER CODE END gone */\n"
        new = "/* USER CODE BEGIN 1 */\n\n/* USER CODE END 1 */\n/* USER CODE BEGIN 2 */\n\n/* USER CODE END 2 */\n"
        out = P.merge_user_code(old, new)
        self.assertIn("/* USER CODE BEGIN 1 */\nint x;\n/* USER CODE END 1 */", out)
        self.assertIn("USER CODE kept from previous version (section gone no longer exists)", out)
        self.assertIn("int y;", out)
        self.assertNotIn("/* c */", out)          # nested comments are escaped so the block stays one comment
        self.assertEqual(P.merge_user_code(out, new), out)

    def test_same_config_is_identity(self):
        self.assertEqual(self.s["same"]["files"], self.s["old"])

    def test_user_code_survives_config_change(self):
        b = self.s["b"]["files"]
        self.assertIn("#include <string.h>", section(b["main.c"], "Includes"))
        self.assertIn("volatile uint32_t tim_ticks", section(b["main.c"], "PV"))
        self.assertIn("user default task", section(b["main.c"], "5"))
        self.assertIn("tim_ticks++", section(b["main.c"], "Callback 1"))
        self.assertIn("user_helper", section(b["main.c"], "4"))
        self.assertIn("uint32_t user_helper(void);", section(b["main.h"], "EFP"))
        self.assertIn("user msp global", section(b["stm32f4xx_hal_msp.c"], "MspInit 1"))
        # new configuration is there
        self.assertIn("MX_TIM3_Init();", b["main.c"])
        self.assertNotIn("MX_TIM2_Init", b["main.c"])
        self.assertIn("#define LED2_Pin GPIO_PIN_5", b["main.h"])
        self.assertIn("void StartBlink(void *argument)", b["main.c"])
        # start calls: stale TIM2 call removed, TIM3 call added
        s2 = section(b["main.c"], "2")
        self.assertNotIn("htim2", s2)
        self.assertIn("HAL_TIM_Base_Start_IT(&htim3);", s2)

    def test_removed_sections_are_kept_in_comment(self):
        b = self.s["b"]
        tail = b["files"]["main.c"].split("/* USER CODE END 6 */", 1)[1]
        self.assertIn("(section StartTask02 no longer exists)", tail)
        self.assertIn("user task 2", tail)
        self.assertIn("(section TIM2_Init 2 no longer exists)", tail)
        self.assertIn("user msp tim2", b["files"]["stm32f4xx_hal_msp.c"].split("/* USER CODE END 1 */")[-1])
        self.assertTrue(any("no longer exist" in n and "StartTask02" in n for n in b["notes"]))
        # regenerating again keeps them and changes nothing
        self.assertEqual(self.s["b2"]["files"], b["files"])

    def test_enabling_freertos_warns_about_own_callback(self):
        cases = load_cases()
        c = cases["pll84_tim2_interrupt"]
        old = add_user_code(P.generate(c["config"])["files"], c["user_code"])
        cfg = json.loads(json.dumps(c["config"]))
        cfg["freertos"] = {"enabled": True}
        r = P.generate(cfg, old_files=old)
        self.assertTrue(any("defines HAL_TIM_PeriodElapsedCallback" in n for n in r["notes"]), r["notes"])

    def test_kept_code_comes_back(self):
        c = self.s["c"]["files"]["main.c"]
        self.assertIn("user task 2", section(c, "StartTask02"))
        self.assertNotIn("(section StartTask02 no longer exists)", c)
        self.assertIn("(section TIM2_Init 2 no longer exists)", c)


@unittest.skipUnless(emulator_available(), "ARM compiler or Renode not installed")
class EmulatorCases(unittest.TestCase):
    """Build + run every case in the emulator (2 at a time)."""
    results = {}

    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        jobs = {}
        for name, case in cls.cases.items():
            r = P.generate(case["config"])
            files = P.generate(case["config"], old_files=add_user_code(r["files"], case.get("user_code")))["files"]
            jobs[name] = (files, case.get("seconds", 2), case.get("headless_args", []))
        jobs["merge_regenerated"] = (merge_scenario()["b"]["files"], 1, [])
        with ThreadPoolExecutor(2) as ex:
            futs = {n: ex.submit(run_headless, *j) for n, j in jobs.items()}
            cls.results = {n: f.result() for n, f in futs.items()}

    def check(self, name, exp):
        d = self.results[name]
        self.assertNotIn("crash", d, d.get("crash"))
        self.assertTrue(d["build_ok"], f"{name}: build failed: {d['diags']}")
        bad = [x for x in d["diags"] if x["sev"] in ("error", "warning")]
        self.assertEqual(bad, [], f"{name}: compiler diagnostics")
        check_err = [i["msg"] for i in d["issues"] if i["sev"] == "error"]
        if exp.get("check_errors"):
            for sub in exp["check_errors"]:
                self.assertTrue(any(sub in m for m in check_err), f"{name}: expected check error '{sub}': {check_err}")
        else:
            self.assertEqual(check_err, [], f"{name}: check[error] issues")
        self.assertIsNone(d.get("emu_msg"), f"{name}: SIMULATOR MESSAGE")
        self.assertNotIn(d.get("final_func"), CRASH_FUNCS, f"{name}: CPU ended in {d.get('final_func')}")
        pins = d.get("pins", {})
        for pin, (lo, hi) in exp.get("toggles", {}).items():
            n = len(pins.get(pin, [])) - 1
            self.assertTrue(lo <= n <= hi, f"{name}: {pin} changed {n} times, expected {lo}..{hi}: {pins.get(pin, [])[:8]}")
        for pin, t in exp.get("first_change_after_ms", {}).items():
            self.assertGreaterEqual(pins[pin][1][0], t, f"{name}: {pin} changed too early")
        for pin, (dc, min_edges) in exp.get("pwm", {}).items():
            tr = pins.get(pin, [])
            self.assertGreaterEqual(len(tr), min_edges, f"{name}: {pin} has only {len(tr)} edges (no PWM?)")
            self.assertAlmostEqual(duty(tr), dc, delta=5, msg=f"{name}: {pin} duty")
        for pin in exp.get("silent", []):
            self.assertLessEqual(len(pins.get(pin, [])), 1, f"{name}: {pin} should not change")
        for port, text in exp.get("uart", {}).items():
            self.assertIn(text, d.get("uart", {}).get(port, ""), f"{name}: UART output")
        return d

    def test_merge_regenerated_builds(self):
        self.check("merge_regenerated", {"toggles": {"PC13": [15, 25]}})

    def test_stack_overflow_keeps_original_task_name(self):
        # Damage the canary and TCB name independently to trigger the actual FreeRTOS check.
        firmware = """
#include "stm32f4xx_hal.h"
#include "FreeRTOS.h"
#include "task.h"
#include "cmsis_os2.h"

static StackType_t stack[128];
static StaticTask_t tcb;

static void failing_task(void *arg) {
    (void)arg;
    taskENTER_CRITICAL();
    pcTaskGetName(NULL)[0] = 'X';
    stack[0] = 0;
    taskEXIT_CRITICAL();
    taskYIELD();
    for (;;) {}
}

int main(void) {
    HAL_Init();
    xTaskCreateStatic(failing_task, "ŽutiTask", 128, NULL, 2, stack, &tcb);
    vTaskStartScheduler();
    for (;;) {}
}
"""
        d = run_headless({"main.c": firmware}, 0.5)
        self.assertNotIn("crash", d, d.get("crash"))
        self.assertTrue(d["build_ok"], d["diags"])
        self.assertEqual(d.get("emu_msg"), "Stack overflow in task 'ŽutiTask' - give it a bigger stack_size")


def _make_case_test(name):
    def t(self):
        self.check(name, self.cases[name].get("expect", {}))
    t.__name__ = f"test_{name}"
    t.__doc__ = load_cases()[name].get("description")
    return t


for _n in load_cases():
    setattr(EmulatorCases, f"test_{_n}", _make_case_test(_n))


if __name__ == "__main__":
    unittest.main(verbosity=2)
