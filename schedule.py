#!/usr/bin/env python3
"""Install / remove the hourly market-hours job (macOS launchd). Standard library only.

    python3 schedule.py install     # runs `ptrade.py today` at :31 past 09:31 ... 15:31 IST, Monday to Friday
    python3 schedule.py status
    python3 schedule.py uninstall

:31 because a 15-minute bar closing at :30 has settled by then; 09:31 is the first full bar, 15:31 the last.
The Mac must be on (a job missed while it sleeps runs when it wakes). No NSE holiday list is kept: holidays just
find no new bars. Output: data/logs/hourly.log. The Mac's clock must be on IST for the times to line up.
"""

import os
import plistlib
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LABEL = "com.papertrader.hourly"
PLIST = os.path.expanduser("~/Library/LaunchAgents/%s.plist" % LABEL)


def plist():
    log = os.path.join(HERE, "data", "logs", "hourly.log")
    return {"Label": LABEL, "WorkingDirectory": HERE,
            "ProgramArguments": [sys.executable, os.path.join(HERE, "ptrade.py"), "today"],
            "StartCalendarInterval": [{"Weekday": d, "Hour": h, "Minute": 31} for d in range(1, 6) for h in range(9, 16)],
            "StandardOutPath": log, "StandardErrorPath": log}


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def main(argv):
    uid = str(os.getuid())
    cmd = (argv or ["status"])[0]
    if cmd == "install":
        os.makedirs(os.path.join(HERE, "data", "logs"), exist_ok=True)
        os.makedirs(os.path.dirname(PLIST), exist_ok=True)
        with open(PLIST, "wb") as f:
            plistlib.dump(plist(), f)
        launchctl("bootout", "gui/" + uid + "/" + LABEL)
        r = launchctl("bootstrap", "gui/" + uid, PLIST)
        print("installed %s%s" % (PLIST, "" if r.returncode == 0 else "  (launchctl: %s)" % r.stderr.strip()))
        return r.returncode
    if cmd == "uninstall":
        launchctl("bootout", "gui/" + uid + "/" + LABEL)
        if os.path.exists(PLIST):
            os.remove(PLIST)
        print("removed")
        return 0
    r = launchctl("print", "gui/%s/%s" % (uid, LABEL))
    print("loaded" if r.returncode == 0 else "not loaded", "| plist", "present" if os.path.exists(PLIST) else "absent")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
