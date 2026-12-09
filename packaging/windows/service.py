"""Launch the installed trading terminal with machine-wide configuration."""

import os
from pathlib import Path

from fx_trading_platform.application.terminal import launch_terminal
from fx_trading_platform.config import load_settings
from pydantic import ValidationError


if __name__ == "__main__":
    data_dir = Path(os.environ["PROGRAMDATA"]) / "FX-Maestro"
    os.chdir(data_dir)
    os.environ["BASE_DIR"] = str(data_dir)
    try:
        raise SystemExit(launch_terminal(load_settings(), service=True))
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        raise SystemExit(f"Invalid FX-Maestro configuration fields: {fields}") from None
