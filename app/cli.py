import argparse
from pathlib import Path
from typing import Any

from app.db import DB_PATH
from app.scenarios import replay_scenario, reset_database


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="NeuraHack Water Operations CLI")
    commands = parser.add_subparsers(dest="command", required=True)

    reset_parser = commands.add_parser("reset", help="restore the clean demo baseline")
    reset_parser.add_argument("--db", type=Path, default=DB_PATH)

    replay_parser = commands.add_parser("replay", help="replay a scenario A through E")
    replay_parser.add_argument("scenario", choices=("A", "B", "C", "D", "E"))
    replay_parser.add_argument("--db", type=Path, default=DB_PATH)

    arguments = parser.parse_args(argv)
    if arguments.command == "reset":
        result = reset_database(arguments.db)
        print(
            "Reset complete: "
            f"{sum(result['baseline_counts'].values())} baseline rows, "
            f"{result['generated_metric_rows']} generated metrics, "
            f"{result['seeded_cases']} seeded cases, "
            f"{result['invalid_rows_quarantined']} quarantined rows."
        )
        return

    result = replay_scenario(arguments.scenario, arguments.db)
    print(f"Scenario {result['scenario']} replayed.")
    _print_queue("Before", result["before_queue"])
    _print_queue("After", result["after_queue"])
    _print_details(result["details"])


def _print_queue(label: str, queue: list[dict[str, Any]]) -> None:
    top = queue[:3]
    formatted = ", ".join(
        f"{row['rank']}. {row['dma_id']} ({row['policy_action']})"
        for row in top
    )
    print(f"{label} top 3: {formatted or 'empty'}")


def _print_details(details: dict[str, Any]) -> None:
    if "dmas" in details:
        for dma_id, row in details["dmas"].items():
            print(
                f"{dma_id}: feed={row['pressure_feed_status']}, "
                f"rank_frozen={row['rank_frozen']}, role_gaps={row['role_gaps']}"
            )
        return
    row = details.get("dma")
    if row is not None:
        report_counts = ""
        if "raw_report_count" in details:
            report_counts = (
                f", reports={details['raw_report_count']}/"
                f"{details['unique_report_count']} raw/unique"
            )
        print(
            f"Scenario result: {row['dma_id']} rank={row['rank']}, "
            f"action={row['policy_action']}, confidence={row['confidence']}, "
            f"patterns={row['patterns']}{report_counts}"
        )
    case = details.get("case")
    if case is not None:
        print(
            f"Case {case['case_id']}: status={case['status']}, "
            f"owner={case['owner']}, resolution={case['resolution_code']}"
        )


if __name__ == "__main__":
    main()
