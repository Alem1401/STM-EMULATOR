"""
Builds pasted STM32F401 code: analyse -> generate the missing CubeMX files -> compile -> link.
Libraries (HAL, FreeRTOS) are compiled once and cached in build/cache.
"""
import glob, hashlib, os, re, shutil, subprocess, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from . import analyze as A, cubegen as G

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "vendor")
BUILD = os.path.join(ROOT, "build")
CACHE = os.path.join(BUILD, "cache")
LD = os.path.join(ROOT, "common", "stm32f4.ld")

HAL_INC = os.path.join(VENDOR, "STM32F4xx_HAL_Driver", "Inc")
HAL_SRC = os.path.join(VENDOR, "STM32F4xx_HAL_Driver", "Src")
CMSIS_INC = [os.path.join(VENDOR, "CMSIS", "Include"), os.path.join(VENDOR, "CMSIS", "Device", "Include")]
SYSTEM_C = os.path.join(VENDOR, "CMSIS", "Device", "Source", "system_stm32f4xx.c")
RTOS = os.path.join(VENDOR, "FreeRTOS", "Source")
RTOS_INC = [os.path.join(RTOS, "include"), os.path.join(RTOS, "portable", "GCC", "ARM_CM3")]
CPU = ["-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft"]
BASE_DEFS = ["-DSTM32F401xC", "-DUSE_HAL_DRIVER"]

GCC_GLOBS = [r"C:\ST\STM32CubeIDE_*\STM32CubeIDE\plugins\*gnu-tools-for-stm32*\tools\bin\arm-none-eabi-gcc.exe",
             r"C:\Program Files*\Arm GNU Toolchain*\*\bin\arm-none-eabi-gcc.exe",
             r"C:\Program Files*\GNU Arm Embedded Toolchain\*\bin\arm-none-eabi-gcc.exe",
             os.path.join(ROOT, "tools", "*", "bin", "arm-none-eabi-gcc.exe")]

HINTS = [
    (r"expected expression before '\)' token \(inside macro pdMS_TO_TICKS\)",
     "pdMS_TO_TICKS() needs a number of milliseconds, e.g. pdMS_TO_TICKS(100). To wait as long as needed (mutex/semaphore) use portMAX_DELAY."),
    (r"expected '=', ',', ';', 'asm' or '__attribute__' before '\{' token",
     "The line(s) just ABOVE this one are not finished: usually a function header without a body, or a missing ';' or '}'."),
    (r"expected declaration specifiers before", "Something above this line is not closed - look for a missing '}' or a function header without a body."),
    (r"expected '\{' at end of input|expected declaration or statement at end of input",
     "A '{' is not closed with '}' - count your braces (each function, if, for and while needs both)."),
    (r"expected ';' before", "A ';' is missing at the end of the previous statement."),
    (r"'(\w+)_Pin' undeclared|'(\w+)_GPIO_Port' undeclared",
     "This is a CubeMX pin label (defined in main.h). Pick the real pin for it in the 'Pin labels' box, or use GPIO_PIN_x / GPIOx."),
    (r"'(\w+)' undeclared", "This name does not exist. Check spelling (C is case-sensitive) or declare the variable first."),
    (r"implicit declaration of function '(HAL_\w+|osDelay|vTask\w+|xTask\w+|xSemaphore\w+|xQueue\w+)'",
     "Spelling mistake in a HAL/FreeRTOS function name, or a missing #include (task.h, semphr.h, queue.h)."),
    (r"implicit declaration of function", "The function is used before it is declared - add a prototype at the top or check spelling."),
    (r"redefinition of '(\w+)'", "This function/variable already exists - you have it twice. Keep only one."),
    (r"multiple definition of `(\w+)'", "The same function is defined in two places. Keep only one."),
    (r"undefined reference to `(\w+)'", "You call/use this function but it is never written (or spelled differently). Write the function or fix the name."),
    (r"conflicting types for '(\w+)'", "The prototype and the function don't match (different parameters or return type)."),
    (r"too few arguments to function|too many arguments to function", "Wrong number of arguments - compare with how the function is declared."),
    (r"incompatible pointer type|makes pointer from integer|makes integer from pointer",
     "Wrong kind of argument: did you forget '&' (e.g. &htim3) or pass a value where a pointer is expected?"),
    (r"No such file or directory", "This #include file doesn't exist in the simulator. CubeMX headers like main.h are generated automatically; other custom headers must be pasted as extra files."),
    (r"region `FLASH' overflowed|region `RAM' overflowed", "The program is too big for the STM32F401CC (256 KB flash / 64 KB RAM). Reduce big arrays or task stacks."),
    (r"control reaches end of non-void function", "A function that returns a value has a path without 'return'."),
    (r"lvalue required", "You are assigning to something that can't be assigned (check '=' vs '==')."),
    (r"suggest parentheses around assignment used as truth value", "'=' inside an if() assigns! To compare use '=='."),
]


def find_gcc():
    for g in GCC_GLOBS:
        hits = sorted(glob.glob(g))
        if hits:
            return hits[-1]
    return shutil.which("arm-none-eabi-gcc")


def tool(gcc, name):
    return gcc.replace("arm-none-eabi-gcc", "arm-none-eabi-" + name)


def validate_source_files(files):
    """Names are flat workspace filenames, including on Windows."""
    if not isinstance(files, dict):
        raise ValueError("Files must be an object mapping filenames to text.")
    seen = set()
    for name, content in files.items():
        if (not isinstance(name, str) or not name or name[-1] in " ."
                or any(c in '/\\:*?"<>|' or ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
                or re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]",
                                name.split(".", 1)[0].rstrip(" "), re.I)):
            raise ValueError(f"Invalid workspace filename: {name!r}")
        if name.casefold() in seen:
            raise ValueError(f"Duplicate workspace filename: {name!r}")
        if not isinstance(content, str):
            raise ValueError(f"File contents must be text: {name!r}")
        seen.add(name.casefold())


def _h(*parts):
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p).encode())
    return h.hexdigest()[:10]


def _compile_many(gcc, srcs, flags, outdir):
    os.makedirs(outdir, exist_ok=True)
    def cc(src):
        obj = os.path.join(outdir, os.path.basename(src).rsplit(".", 1)[0] + ".o")
        r = subprocess.run([gcc, *flags, "-c", src, "-o", obj], capture_output=True, text=True)
        return src, obj, r.returncode, r.stderr
    with ThreadPoolExecutor(max(4, os.cpu_count() or 4)) as ex:
        return list(ex.map(cc, srcs))


_LIB_LOCK = threading.Lock()


def lib(gcc, name, srcs, flags, key, progress=None):
    with _LIB_LOCK:
        return _lib(gcc, name, srcs, flags, key, progress)


def _lib(gcc, name, srcs, flags, key, progress=None):
    path = os.path.join(CACHE, f"lib{name}-{key}.a")
    if os.path.exists(path):
        return path
    if progress:
        progress(f"First run: compiling {name} library ({len(srcs)} files, only once) ...")
    os.makedirs(CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{name}-{key}-", dir=CACHE) as staging:
        res = _compile_many(gcc, srcs, flags, staging)
        bad = [r for r in res if r[2] != 0]
        if bad:
            raise RuntimeError(f"{name} library failed to compile:\n" + bad[0][3][-3000:])
        archive = os.path.join(staging, "lib.a")
        subprocess.run([tool(gcc, "ar"), "rcs", archive, *[r[1] for r in res]], check=True)
        try:
            os.replace(archive, path)
        except PermissionError:
            # On Windows a linker may already have the other build's complete archive open.
            if not os.path.isfile(path):
                raise
    return path


def friendly(diags, files):
    for d in diags:
        for pat, hint in HINTS:
            if re.search(pat, d["msg"]):
                d["hint"] = hint
                break
        if d.get("file") in files and d.get("line"):
            lines = files[d["file"]].splitlines()
            if 0 < d["line"] <= len(lines):
                d["code"] = lines[d["line"] - 1].strip()
    return diags


def parse_gcc(text, work):
    diags = []
    for line in text.splitlines():
        m = re.match(r"^(.*?):(\d+):(\d+):\s+(error|warning|fatal error|note):\s+(.*)$", line)
        if m:
            f = os.path.basename(m.group(1))
            sev = "error" if "error" in m.group(4) else m.group(4)
            if sev == "note":
                # error inside a library macro (e.g. pdMS_TO_TICKS in projdefs.h): point it at the student's line
                em = re.match(r"in expansion of macro '(\w+)'", m.group(5))
                if em and diags and f.endswith(".c") and not diags[-1].get("moved") and not diags[-1]["file"].endswith(".c"):
                    diags[-1].update(file=f, line=int(m.group(2)), col=int(m.group(3)), moved=True,
                                     msg=diags[-1]["msg"] + f" (inside macro {em.group(1)})")
                continue
            diags.append({"file": f, "line": int(m.group(2)), "col": int(m.group(3)), "sev": sev, "msg": m.group(5)})
            continue
        m = re.search(r"(undefined reference to `[^']+'|multiple definition of `[^']+'|region `\w+' overflowed.*)", line)
        if m:
            fm = re.match(r"^(?:.*[/\\])?([\w.]+?\.c):\(?.*?\)?:?(\d+)?", line)
            diags.append({"file": fm.group(1) if fm and fm.group(1).endswith(".c") else None, "line": None, "col": None,
                          "sev": "error", "msg": m.group(1)})
    seen, out = set(), []
    for d in diags:
        k = (d["file"], d["line"], d["msg"])
        if k not in seen:
            seen.add(k); out.append(d)
    return out


def build(files, label_map=None, progress=None, out_dir=None):
    """files: {name: text}. Returns dict(ok, elf, diags, analysis, generated, notes, log).
    out_dir: private build folder (so the GUI and command-line runs never overwrite each other)."""
    validate_source_files(files)
    out_dir = out_dir or os.path.join(BUILD, "default")
    WORK = os.path.join(out_dir, "work")
    gcc = find_gcc()
    an = A.analyze(files, label_map)
    if not gcc:
        return {"ok": False, "diags": [{"sev": "error", "file": None, "line": None, "msg": "ARM compiler not found.",
                                        "hint": "Install STM32CubeIDE (or the Arm GNU Toolchain). See the Setup tab."}],
                "analysis": an, "generated": {}, "notes": [], "log": ""}
    gen, notes, info = G.generate(files, an)
    rt = an["rtos"]["api"]
    mode = G.systick_mode(an, info)
    if os.path.lexists(WORK):
        shutil.rmtree(WORK)
    os.makedirs(WORK)
    # Match overrides case-insensitively so each filename points to the same source on every OS.
    sources = {n.casefold(): (n, t) for n, t in gen.items()}
    sources.update({n.casefold(): (n, t) for n, t in files.items()})
    for name, text in sources.values():
        if name.lower().endswith("stm32f4xx_hal_conf.h"):
            continue  # the simulator's own HAL configuration is always used
        open(os.path.join(WORK, name), "w", encoding="utf-8", newline="\n").write(text)
    shutil.copy(os.path.join(G.TEMPLATES, "stm32f4xx_hal_conf.h"), os.path.join(WORK, "stm32f4xx_hal_conf.h"))

    defs = BASE_DEFS + [f"-DEMU_SYSTICK_MODE={mode}", f"-DEMU_HAS_TIMEBASE={1 if an.get('timebase') else 0}"]
    incs = [WORK, HAL_INC, *CMSIS_INC]
    rtos_srcs = []
    if rt:
        defs += ["-DEMU_RTOS", f"-DUSE_CUSTOM_SYSTICK_HANDLER_IMPLEMENTATION={1 if mode == 2 else 0}"]
        incs += RTOS_INC
        if rt == "cmsis_v1":
            incs.append(os.path.join(RTOS, "CMSIS_RTOS")); rtos_srcs.append(os.path.join(RTOS, "CMSIS_RTOS", "cmsis_os.c"))
        else:
            incs.append(os.path.join(RTOS, "CMSIS_RTOS_V2"))
            if rt == "cmsis_v2" or re.search(r'#\s*include\s*"cmsis_os2?\.h"', "\n".join(files.values())):
                rtos_srcs.append(os.path.join(RTOS, "CMSIS_RTOS_V2", "cmsis_os2.c"))
    common = CPU + defs + [f"-I{i}" for i in incs] + ["-ffunction-sections", "-fdata-sections"]
    log = []
    say = lambda s: (log.append(s), progress and progress(s))

    hal = lib(gcc, "hal", [s for s in glob.glob(os.path.join(HAL_SRC, "*.c")) if "template" not in s],
              CPU + BASE_DEFS + [f"-I{i}" for i in [os.path.join(G.TEMPLATES), HAL_INC, *CMSIS_INC]] +
              ["-Os", "-g", "-ffunction-sections", "-fdata-sections"],
              _h(open(os.path.join(G.TEMPLATES, "stm32f4xx_hal_conf.h")).read(), CPU), say)
    libs = [hal]
    if rt:
        kernel = [os.path.join(RTOS, f) for f in ("tasks.c", "queue.c", "list.c", "timers.c", "event_groups.c", "stream_buffer.c", "croutine.c")]
        kernel += [os.path.join(RTOS, "portable", "GCC", "ARM_CM3", "port.c"), os.path.join(RTOS, "portable", "MemMang", "heap_4.c")]
        cfg = gen.get("FreeRTOSConfig.h") or files.get("FreeRTOSConfig.h", "")
        rlib_flags = CPU + BASE_DEFS + ["-DEMU_RTOS"] + [f"-I{i}" for i in [WORK, HAL_INC, *CMSIS_INC, *RTOS_INC]] + \
            ["-Os", "-g", "-ffunction-sections", "-fdata-sections"]
        with open(kernel[0], "rb") as tasks_source:
            kernel_key = _h(cfg, CPU, tasks_source.read())
        libs.insert(0, lib(gcc, "freertos", kernel, rlib_flags, kernel_key, say))

    user_c = [n for n in files if n.endswith(".c")]
    user_names = {n.casefold() for n in files}
    gen_c = [n for n in gen if n.endswith(".c") and n.casefold() not in user_names]
    srcs = [os.path.join(WORK, n) for n in user_c + gen_c] + rtos_srcs + [SYSTEM_C]
    say("Compiling " + ", ".join(user_c) + " ...")
    res = _compile_many(gcc, srcs, common + ["-O0", "-g3", "-std=gnu11", "-Wall", "-Wno-unused-variable",
                                             "-Wno-unused-but-set-variable", "-Wno-unused-function"], os.path.join(WORK, "obj"))
    out_text = "\n".join(r[3] for r in res)
    diags = parse_gcc(out_text, WORK)
    ok = all(r[2] == 0 for r in res)
    elf = os.path.join(out_dir, "app.elf")
    if ok:
        say("Linking ...")
        objs = [r[1] for r in res]
        r = subprocess.run([gcc, *CPU, f"-T{LD}", f"-L{os.path.dirname(LD)}", "-nostartfiles", "--specs=nano.specs",
                            "--specs=nosys.specs", "-Wl,--gc-sections", f"-Wl,-Map={os.path.join(out_dir, 'app.map')}",
                            "-u", "_printf_float", *objs, "-Wl,--start-group", *libs, "-lc", "-lm", "-lnosys",
                            "-Wl,--end-group", "-o", elf], capture_output=True, text=True)
        out_text += "\n" + r.stderr
        diags += parse_gcc(r.stderr, WORK)
        ok = r.returncode == 0
    diags = friendly(diags, {**files, **gen})
    # warnings from generated/library files are noise for students
    diags = [d for d in diags if d["sev"] == "error" or d.get("file") in files]
    return {"ok": ok, "elf": elf if ok else None, "diags": diags, "analysis": an, "generated": gen, "notes": notes,
            "log": "\n".join(log) + "\n" + out_text.strip(), "systick_mode": mode}
