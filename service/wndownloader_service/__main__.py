"""``python -m service.wndownloader_service`` entry point."""

from __future__ import annotations

import sys

from service.wndownloader_service.run_service import main

if __name__ == "__main__":
    sys.exit(main())
