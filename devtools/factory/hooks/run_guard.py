#!/usr/bin/env python3
"""
What the session's hook runs: guard.py, imported rather than run as a script, so Python keeps its compiled form
(`__pycache__/`) between calls instead of compiling ~4,600 lines before every tool call.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard  # noqa: E402

if __name__ == "__main__":
    sys.exit(guard.main())
