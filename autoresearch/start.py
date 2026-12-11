"""Start the HackShield experiment supervisor from the team checkout."""

import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DEFAULT_STATE = REPO.with_name(f"{REPO.name}-autoresearch-state")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("baseline", "smoke", "optimize"), nargs="?", default="smoke")
    parser.add_argument("--rounds", type=int, default=0, help="Limit optimization rounds (0 runs until STOP).")
    parser.add_argument("--codex", help="Override the Codex CLI executable.")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE,
                        help="Supervisor state directory outside the checkout.")
    args = parser.parse_args()
    if args.rounds < 0:
        parser.error("--rounds must be nonnegative")
    prompt = "smoke.md" if args.mode == "smoke" else "experiment.md"
    cmd = [sys.executable, str(ROOT / "loop/optimize.py"),
           "--repo", str(REPO), "--state", str(args.state.resolve()),
           "--evaluator", str(ROOT / "eval/evaluate.py"), "--freeze", str(ROOT / "eval/freeze.json"),
           "--prompt", str(ROOT / "loop/prompts" / prompt),
           "--allow", "src/", "--allow", "tests/unit/"]
    if args.mode == "baseline":
        cmd.append("--baseline-only")
    elif args.mode == "smoke":
        cmd.extend(["--max-rounds", "1", "--agent-timeout", "180"])
    else:
        cmd.extend(["--max-rounds", str(args.rounds)])
    if args.codex:
        cmd.extend(["--codex", args.codex])
    env = os.environ.copy()
    dependencies = ROOT / "dependencies"
    if dependencies.is_dir():
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(dependencies), env.get("PYTHONPATH"))))
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
