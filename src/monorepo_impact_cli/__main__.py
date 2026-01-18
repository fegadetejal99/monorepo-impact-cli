"""Support `python -m monorepo_impact_cli`."""

from __future__ import annotations

import sys

from monorepo_impact_cli.cli import main

if __name__ == "__main__":
    sys.exit(main())
