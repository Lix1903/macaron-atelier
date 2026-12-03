import argparse
import asyncio

from app.database.session import dispose_database
from app.services.order_notifications import list_dead_letter_notifications, redrive_dead_letter_notification


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect or requeue order notification dead letters.")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument(
        "--list-dead-letter", action="store_true", help="List dead-letter IDs and safe metadata."
    )
    actions.add_argument("--retry", type=int, metavar="ID", help="Requeue a dead-letter notification by ID.")
    return parser.parse_args()


async def run() -> int:
    args = parse_args()
    try:
        if args.list_dead_letter:
            entries = await list_dead_letter_notifications()
            if not entries:
                print("No dead-letter order notifications.")
                return 0
            for entry in entries:
                print(
                    f"id={entry.id} attempts={entry.attempt_count} redrives={entry.redrive_count} "
                    f"error={entry.last_error or 'unknown'} kind={entry.last_error_kind or 'unknown'} "
                    f"created_at={entry.created_at.isoformat()} "
                    f"dead_lettered_at={entry.dead_lettered_at.isoformat() if entry.dead_lettered_at else 'unknown'}"
                )
            return 0

        if args.retry is None:
            return 2
        queued = await redrive_dead_letter_notification(args.retry)
        if not queued:
            print(f"Dead-letter notification {args.retry} was not found.")
            return 1
        print(f"Dead-letter notification {args.retry} queued for delivery.")
        return 0
    finally:
        await dispose_database()


def main() -> None:
    raise SystemExit(asyncio.run(run()))


if __name__ == "__main__":
    main()
