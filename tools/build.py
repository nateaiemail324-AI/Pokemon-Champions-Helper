import os, sys
LB = os.path.join(sys.prefix, "Library", "bin")
os.environ["PATH"] = LB + os.pathsep + os.environ.get("PATH", "")
from PyInstaller.__main__ import run
run(["--noconfirm", "--onefile", "--windowed", "--name", "Team Planner",
     "--icon", "icon.ico", "--paths", LB, "--hidden-import", "openpyxl",
     "--add-data", "champions_mc_all_matchups.csv" + os.pathsep + ".",
     "team_planner.pyw"])
