"""Create STM32-Simulator.zip to share with classmates (without build caches / personal workspace)."""
import os, zipfile
ROOT = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {"build", "__pycache__", "_bugs", "_private", ".git"}
SKIP_FILES = {"workspace.json", "settings.json", "make_zip.py"}
out = os.path.join(os.path.dirname(ROOT), "STM32-Simulator.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for d, dirs, files in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f in SKIP_FILES or f.endswith(".pyc"):
                continue
            p = os.path.join(d, f)
            src = "\\\\?\\" + os.path.abspath(p) if os.name == "nt" else p   # long Windows paths
            z.write(src, os.path.join("STM32-Simulator", os.path.relpath(p, ROOT)))
print(out, round(os.path.getsize(out) / 1e6, 1), "MB")
