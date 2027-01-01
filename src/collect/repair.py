"""Fill a finished month's short sources from the publishers' own lists, and write its health again."""
import argparse

from .runner import repair_month


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config_path", nargs="?", default="src/collect/config.yaml")
    parser.add_argument("output_base", nargs="?", default="data/sources")
    parser.add_argument("--report-month", required=True, help="Issue month in YYYY-MM form")
    args = parser.parse_args()
    results = repair_month(args.config_path, args.output_base, args.report_month)
    for result in results:
        if result["status"] != "ok" or result.get("notes"):
            print(f"{result['source']}: {result['status']}" + "".join(f"; {note}" for note in result.get("notes", [])))
    return int(any(r["status"] != "ok" for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
