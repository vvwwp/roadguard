"""Export or verify the frozen OpenAPI document for the MVP release."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from roadguard.api import create_app

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "openapi.json"


def _serialized_openapi() -> str:
    return (
        json.dumps(
            create_app().openapi(),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    rendered = _serialized_openapi()
    if args.check:
        if not output.is_file() or output.read_text(encoding="utf-8") != rendered:
            raise SystemExit(f"frozen OpenAPI document is stale: {output}")
        print(f"verified frozen OpenAPI document: {output}")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8")
    print(f"wrote frozen OpenAPI document: {output}")


if __name__ == "__main__":
    main()
