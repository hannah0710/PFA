"""Platform-wide settings, read from the environment with local defaults.

Nothing here is a credential: the biz.pfa.com token only ever lives in the
backend process's memory (see integrations/pfa/auth.py).
"""

import os
from pathlib import Path

#: platform/ — backend/src/pfa_tools/core/config.py is four levels below it.
PLATFORM_DIR = Path(__file__).resolve().parents[4]

#: Where every tool keeps its pulled data, settings and pasted lists.
DATA_DIR = Path(os.environ.get("PFA_DATA_DIR") or Path.home() / ".pfa-tools")

#: The built frontend, served by the backend in `./pfa web`.
FRONTEND_BUILD = Path(os.environ.get("PFA_FRONTEND_BUILD") or PLATFORM_DIR / "frontend" / "build")

PORT = int(os.environ.get("PFA_PORT") or 8770)

#: Shown on /api/health, so `./pfa web` can tell its own server from another
#: program holding the port.
APP_NAME = "PFA Tools"


def tool_dir(tool: str) -> Path:
    path = DATA_DIR / tool
    path.mkdir(parents=True, exist_ok=True)
    return path
