"""Install the Wine terminal as a per-user launchd agent. No root or LIVE credentials."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

LABEL = "local.fx-maestro.terminal"
PROJECT = Path(__file__).resolve().parents[2]


def manifest(wine):
    return {
        "Label": LABEL,
        "WorkingDirectory": str(PROJECT),
        "ProgramArguments": ["/bin/sh", str(PROJECT / "run.sh"), "--terminal", "--mode", "DEMO"],
        "EnvironmentVariables": {
            "FX_WINE": wine,
            "WINEPREFIX": os.environ.get("WINEPREFIX", str(Path.home() / ".mt5")),
            "FX_WINE_PYTHON": os.environ.get("FX_WINE_PYTHON", r"C:\Python312\python.exe"),
            "PATH": os.environ["PATH"],
        },
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "Umask": 0o077,
    }


def main(action):
    wine = shutil.which(os.environ.get("FX_WINE", "wine"))
    if action == "render":
        sys.stdout.buffer.write(plistlib.dumps(manifest(wine or "wine")))
        return
    if sys.platform != "darwin" or os.getuid() == 0:
        raise SystemExit("Run as the signed-in macOS user.")
    target = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    domain = f"gui/{os.getuid()}"
    if action == "install":
        if not wine:
            raise SystemExit("Set FX_WINE to your Wine executable.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            plistlib.dump(manifest(wine), output)
        subprocess.run(["launchctl", "bootstrap", domain, str(target)], check=True)
    elif action == "uninstall":
        subprocess.run(["launchctl", "bootout", domain + "/" + LABEL], check=False)
        target.unlink(missing_ok=True)
    else:
        raise SystemExit("Usage: python3 packaging/macos/agent.py install|uninstall|render")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "")
