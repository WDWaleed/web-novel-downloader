"""Export the local service's OpenAPI contract.

The desktop client's TypeScript types are generated from this document so the
frontend and FastAPI schemas cannot drift silently. The app is created in a
temporary data directory so generating types never touches the real library.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from service.wndownloader_service.main import create_app  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="wndownloader-openapi-") as temp:
        root = Path(temp)
        os.environ["WNDOWNLOADER_DATA_DIR"] = str(root / "data")
        os.environ["WNDOWNLOADER_LOG_DIR"] = str(root / "logs")

        app = create_app(start_background=False, token="openapi-export")
        schema = app.openapi()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
