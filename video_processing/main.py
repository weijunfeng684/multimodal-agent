#!/usr/bin/env python3
"""
Local repository launcher.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from video_trace.command_line import main  # noqa: E402

if __name__ == "__main__":
    main()
