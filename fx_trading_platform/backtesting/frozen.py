"""Fail closed for research only when the preregistered inputs drift."""
from functools import lru_cache
from hashlib import sha256
import json
import logging
from pathlib import Path

MANIFEST = Path(__file__).with_name("frozen.json")


@lru_cache(maxsize=1)
def verify():
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
        base = MANIFEST.parents[1]
        for name, expected in manifest["files"].items():
            content = (base/name).read_bytes().replace(b"\r\n",b"\n")
            if sha256(content).hexdigest() != expected:
                raise ValueError(name)
        return manifest["policy"]
    except (OSError,ValueError,KeyError):
        logging.getLogger(__name__).exception("Frozen study unavailable")
        return None
