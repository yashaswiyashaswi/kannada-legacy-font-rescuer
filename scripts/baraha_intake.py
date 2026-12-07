"""Check completeness of a private Baraha-origin review packet."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.evaluation_inputs import digest_file, local_path, nonblank, read_object, require_keys, require_sha256


_FIELDS = (
    "artifact", "artifact_sha256", "document_family", "authoring_evidence", "font_evidence",
    "layout_evidence", "reviewed_layout", "span_locator", "reference", "reference_sha256",
    "reviewer", "source_permission", "review_permission",
)


def check_packet(packet, base):
    require_keys(packet, _FIELDS)
    if any(not nonblank(packet[key]) for key in _FIELDS):
        raise ValueError("origin packet evidence must be nonblank")
    base = local_path(base)
    for key in ("artifact", "reference"):
        path = Path(packet[key])
        if path.drive or path.is_absolute() or ".." in path.parts:
            raise ValueError("packet files must be local relative paths")
        path = local_path(base / path)
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError("packet file escapes the intake directory")
        if digest_file(path) != require_sha256(packet[key + "_sha256"]):
            raise ValueError("packet digest does not match its file")
        if key == "reference":
            with path.open("rb") as stream:
                ref = stream.read(16385)
            if len(ref) > 16384 or not ref.decode("utf-8").strip():
                raise ValueError("reference must be bounded, nonempty UTF-8")
    return {"packet": "complete_for_human_review", "origin_verified_by_tool": False,
            "independent_eligibility_granted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check_packet(read_object(args.packet), args.packet.parent)))
        return 0
    except (ValueError, OSError, TypeError) as exc:
        print(f"Baraha intake rejected: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
