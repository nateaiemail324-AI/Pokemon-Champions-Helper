"""Build 'Team Planner.exe' with PyInstaller (run from a folder holding the app files and icon.ico)."""
import os
import sys

LB = os.path.join(sys.prefix, "Library", "bin")  # conda Python on Windows keeps Tcl/Tk DLLs here
os.environ["PATH"] = LB + os.pathsep + os.environ.get("PATH", "")
from PyInstaller.__main__ import run  # noqa: E402

args = ["--noconfirm", "--onefile", "--windowed", "--name", "Team Planner", "--icon", "icon.ico", "--paths", LB]
for data in ("champions_data.json", "champions.db"):
    if os.path.exists(data):
        args += ["--add-data", data + os.pathsep + "."]
for mod in ("damage_calc", "database", "theme", "data_tab", "teams", "analysis", "builder_tab", "battle"):
    if os.path.exists(mod + ".py"):
        args += ["--hidden-import", mod]
run(args + ["team_planner.pyw"])
