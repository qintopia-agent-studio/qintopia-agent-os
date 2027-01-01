"""Check the installed weather package. Network access requires explicit --probe."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def inspect(weather, probe=False, *, dependencies_only=False):
    checks = weather.readiness(dependencies_only=dependencies_only)
    ready = all(value == "ready" for value in checks.values())
    report = {
        "mode": "dependencies_only" if dependencies_only else "probe" if probe else "local",
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "checks": checks,
        "ready": ready,
        "primary_status": "not_probed",
    }
    if ready and probe and not dependencies_only:
        report.update(weather.probe_primary())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--dependencies-only",
        action="store_true",
        help="Offline signing self-test with an ephemeral key, without runtime configuration.",
    )
    modes.add_argument(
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
        report = inspect(weather, args.probe, dependencies_only=args.dependencies_only)
    except Exception:
        report = {"ready": False, "error": "health_check_failed"}
    print(json.dumps(report, separators=(",", ":")))
    return 0 if report["ready"] and (not args.probe or report["primary_status"] == "healthy") else 1


if __name__ == "__main__":
    raise SystemExit(main())
