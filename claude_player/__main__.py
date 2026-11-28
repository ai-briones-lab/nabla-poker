"""Run the Claude player:  python -m claude_player --credentials claude.json

The credentials file holds {"username": ..., "password": ...} of an ordinary account on the site.
The Anthropic API key is read from ANTHROPIC_API_KEY. `--selftest` asks the model about one sample
decision and prints the answer, the time it took and what it cost, without touching the site.
"""
import argparse
import asyncio
import json
import logging
import os
import time
from pathlib import Path

from .brain import Brain, Budget, describe
from .client import Player

SAMPLE = {
    "name": "Sample", "sb": 10, "bb": 20, "max_seats": 2, "turn_time": 25,
    "seats": [
        {"seat": 0, "name": "Claude", "stack": 1900, "bet": 0, "bot": False, "in_hand": True},
        {"seat": 1, "name": "Villain", "stack": 1840, "bet": 60, "bot": False, "in_hand": True},
    ],
    "me": {"seat": 0, "hint": "Pair of Kings", "legal": {
        "to_call": 60, "can_check": False, "can_raise": True, "min_to": 120, "max_to": 1900, "is_bet": False}},
    "hand": {"no": 1, "street": "flop", "board": ["Ks", "7d", "2c"], "button": 0, "sb_seat": 0, "bb_seat": 1,
             "total": 260},
}
SAMPLE["seats"][0]["cards"] = ["Kh", "Qh"]
SAMPLE_LOG = ["Claude posts small blind 10", "Villain posts big blind 20", "Claude raise to 50",
              "Villain raise to 100", "Claude call 50", "flop Ks 7d 2c (pot 200)", "Villain bet to 60"]


async def selftest(brain: Brain) -> None:
    started = time.monotonic()
    answer = await brain.ask(describe(SAMPLE, SAMPLE_LOG, [], []), 120)
    print(f"answer: {answer}\ntime: {time.monotonic() - started:.1f}s (the usual turn clock is 25s)"
          f"\nspent this month: ${brain.budget.this_month():.4f}")


def main() -> None:
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=env("CLAUDE_PLAYER_URL", "https://www.open-poker.ch"))
    parser.add_argument("--credentials", default=env("CLAUDE_PLAYER_CREDENTIALS", "claude.json"))
    parser.add_argument("--state-dir", default=env("CLAUDE_PLAYER_STATE", "instance/claude_player"),
                        help="where the monthly spend is remembered")
    parser.add_argument("--model", default=env("CLAUDE_PLAYER_MODEL", "claude-fable-5-2"))
    parser.add_argument("--effort", default=env("CLAUDE_PLAYER_EFFORT", "medium"),
                        choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--budget", type=float, default=float(env("CLAUDE_PLAYER_BUDGET", "90")),
                        help="USD per month; above it the cheap model plays")
    parser.add_argument("--cheap-model", default=env("CLAUDE_PLAYER_CHEAP_MODEL", "claude-haiku-5-5"))
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    brain = Brain(Budget(Path(args.state_dir) / "spend.json", args.budget), args.model, args.effort,
                  args.cheap_model)
    if args.selftest:
        asyncio.run(selftest(brain))
        return
    account = json.loads(Path(args.credentials).read_text())
    asyncio.run(Player(args.url, account["username"], account["password"], brain).run())


if __name__ == "__main__":
    main()
