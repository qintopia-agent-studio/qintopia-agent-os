"""Check the installed weather package. Network access requires explicit --probe."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def inspect(weather, probe=False):
    checks = weather.readiness()
    ready = all(value == "ready" for value in checks.values())
    report = {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "checks": checks,
        "ready": ready,
        "primary_status": "not_probed",
    }
    if ready and probe:
        report.update(weather.probe_primary())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Query all five primary datasets. Requires authorization.",
    )
    args = parser.parse_args()
    try:
        spec = importlib.util.spec_from_file_location(
            "weather", Path(__file__).resolve().parents[1] / "__init__.py"
        )
        weather = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(weather)
        report = inspect(weather, args.probe)
    except Exception:
        report = {"ready": False, "error": "health_check_failed"}
    print(json.dumps(report, separators=(",", ":")))
    return 0 if report["ready"] and (not args.probe or report["primary_status"] == "healthy") else 1


if __name__ == "__main__":
    raise SystemExit(main())
