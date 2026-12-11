#!/usr/bin/env python3
"""Compatibility launcher.

``python whatsduo.py`` continues to work exactly as before v1.7.0; the actual
application now lives in the :mod:`whatsduo` package. See docs/ASSESSMENT.md.
"""

from whatsduo.app import main

if __name__ == "__main__":
    raise SystemExit(main())
