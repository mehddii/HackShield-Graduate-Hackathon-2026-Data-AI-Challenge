"""Run one HackShield candidate per Codex session on a Windows workstation."""

import argparse
from collections import deque
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid

BEST_REF = "refs/heads/hackshield-experiment-best"
GATES = (
    "official_contract", "evidence_schema", "citation_gate",
    "blind_arbiter", "replay", "letter_consistency",
)
METRICS = (
    "dev_case_count", "exact_decision_route_amount", "material_facts_total",
    "material_facts_correct", "wrong_auto", "unnecessary_review",
)


def git(folder, *args):
    return subprocess.run(
        ["git", "-C", str(folder), *args],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()


@contextlib.contextmanager
def lock_state(state):
    """Use an OS-held lock that is released if the supervisor exits."""
    with (state / "supervisor.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@contextlib.contextmanager
def worktree(repo, session, label, commit):
    path = (session / label).resolve()
    if path.parent != session.resolve():
        raise ValueError("Worktree must be directly inside the experiment directory.")
    git(repo, "worktree", "add", "--detach", str(path), commit)
    try:
        yield path
    finally:
        # This path was created by this invocation. The main checkout is untouched.
        git(repo, "worktree", "remove", "--force", str(path))


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(
            ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=10)


def run_logged(command, folder, log, seconds, prompt=None, env=None):
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    with log.open("wb") as output:
        process = subprocess.Popen(
            command, cwd=folder, env=env, stdout=output, stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if prompt is not None else subprocess.DEVNULL,
            **options,
        )
        try:
            process.communicate(
                input=prompt.encode("utf-8") if prompt is not None else None,
                timeout=seconds,
            )
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            kill_tree(process)
            raise
        return process.returncode


def protocol_digest(manifest):
    return hashlib.sha256(manifest.read_bytes()).hexdigest()


def read_score(path, digest):
    score = json.loads(path.read_text(encoding="utf-8-sig"))
    if score.get("protocol_sha256") != digest:
        raise ValueError("Evaluator reported a different frozen protocol.")
    gates = score.get("gates", {})
    if any(type(gates.get(name)) is not bool for name in GATES):
        raise ValueError("Missing or invalid evaluator gate.")
    if any(type(score.get(name)) is not int or score[name] < 0 for name in METRICS):
        raise ValueError("Missing or invalid development count.")
    cases, facts = score["dev_case_count"], score["material_facts_total"]
    if (cases == 0 or facts == 0
            or any(score[k] > cases for k in
                   ("exact_decision_route_amount", "wrong_auto", "unnecessary_review"))
            or score["material_facts_correct"] > facts):
        raise ValueError("Invalid benchmark denominators or counts.")
    return score


def gates_pass(score):
    return all(score["gates"][name] for name in GATES)


def acceptance(best, candidate):
    for key in ("dev_case_count", "material_facts_total"):
        if candidate[key] != best[key]:
            raise ValueError("Development suite denominator changed.")
    if not gates_pass(candidate):
        return "failed_gate"
    for key in ("wrong_auto", "unnecessary_review"):
        if candidate[key] > best[key]:
            return f"regression_{key}"
    for key in ("exact_decision_route_amount", "material_facts_correct"):
        if candidate[key] < best[key]:
            return f"regression_{key}"
    if all(candidate[k] == best[k] for k in METRICS):
        return "no_measurable_gain"
    return "accepted"


def evaluator_score(args, session, label, commit, digest):
    output = session / f"{label}.json"
    with worktree(args.repo, session, f"{label}-tree", commit) as candidate:
        env = {key: value for key, value in os.environ.items()
               if not key.upper().endswith(("_API_KEY", "_ACCESS_TOKEN"))}
        code = run_logged(
            [sys.executable, str(args.evaluator), "--candidate", str(candidate),
             "--suite", "development", "--out", str(output)],
            args.evaluator.parent, session / f"{label}.log", args.eval_timeout,
            env=env,
        )
    if code != 0:
        raise RuntimeError(f"Evaluator exited with code {code}. See {session / (label + '.log')}.")
    return read_score(output, digest)


def record(state, **entry):
    entry["recorded_at"] = datetime.now(timezone.utc).isoformat()
    with (state / "experiments.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"{entry['run']}  {entry['status']}", flush=True)


def recent_experiments(state, limit=8):
    path = state / "experiments.jsonl"
    if not path.exists():
        return ""
    with path.open(encoding="utf-8") as stream:
        rows = deque(stream, maxlen=limit)
    return "".join(rows)[-12000:]


def candidate_commit(args, state, session, best, score):
    prompt = (args.prompt.read_text(encoding="utf-8-sig")
              + "\n\nSupervisor context (metrics are read-only):\n"
              + f"Baseline commit: {best}\n"
              + f"Allowed edit prefixes: {', '.join(args.allow)}\n"
              + f"Baseline development score: {json.dumps(score)}\n"
              + "Recent runs (JSONL):\n" + recent_experiments(state))
    with worktree(args.repo, session, "edit-tree", best) as candidate:
        log = session / "codex.log"
        try:
            code = run_logged(
                [args.codex, "-a", "never", "exec", "--sandbox", "workspace-write",
                 "--ephemeral", "--json", "--output-last-message",
                 str(session / "agent-summary.md"), "-"],
                candidate, log, args.agent_timeout, prompt,
            )
        except subprocess.TimeoutExpired:
            return None, "agent_timeout"
        except FileNotFoundError as error:
            log.write_text(f"Unable to launch {args.codex}: {error}\n", encoding="utf-8")
            return None, "codex_not_found"
        if code != 0:
            return None, f"codex_exit_{code}"
        if git(candidate, "rev-parse", "HEAD") != best:
            return None, "unexpected_git_commit"
        git(candidate, "add", "--all")
        changed = git(candidate, "diff", "--cached", "--name-only", "--no-renames",
                      "-z", best).split("\0")
        changed = [name for name in changed if name]
        if not changed:
            return None, "no_patch"
        if any(not any(name.startswith(prefix) for prefix in args.allow) for name in changed):
            return None, "disallowed_path"
        patch = subprocess.check_output(
            ["git", "-C", str(candidate), "diff", "--cached", "--binary", best],
        )
        (session / "candidate.patch").write_bytes(patch)
        git(candidate, "-c", "user.name=HackShield Experiments", "-c",
            "user.email=hackshield-experiments@localhost",
            "commit", "-m", f"HackShield experiment {session.name}")
        return git(candidate, "rev-parse", "HEAD"), "candidate"


def wait_for_stop(stop, seconds):
    for _ in range(seconds):
        if stop.exists():
            return
        time.sleep(1)


def optimize(args):
    state, stop = args.state, args.state / "STOP"
    digest = protocol_digest(args.freeze)
    evaluator_digest = protocol_digest(args.evaluator)
    pin = state / "protocol.sha256"
    expected_pin = f"{digest}\n{evaluator_digest}\n"
    if pin.exists() and pin.read_text(encoding="ascii") != expected_pin:
        raise RuntimeError("Protocol or evaluator changed. Start a new experiment track after review.")

    def assert_frozen():
        if (protocol_digest(args.freeze) != digest
                or protocol_digest(args.evaluator) != evaluator_digest):
            raise RuntimeError("Frozen manifest or evaluator changed during the run.")
    head = git(args.repo, "rev-parse", "HEAD")
    ref = subprocess.run(
        ["git", "-C", str(args.repo), "rev-parse", "--verify", BEST_REF],
        capture_output=True, text=True,
    )
    best = ref.stdout.strip() if ref.returncode == 0 else head
    if ref.returncode == 0 and not pin.exists():
        raise RuntimeError("Best ref exists with no protocol pin. Use its original state directory.")
    if not pin.exists():
        pin.write_text(expected_pin, encoding="ascii")
    if stop.exists():
        print(f"Stop marker present: {stop}")
        return
    baseline_dir = state / ("baseline-" + uuid.uuid4().hex[:12])
    baseline_dir.mkdir()
    best_score = evaluator_score(args, baseline_dir, "baseline", best, digest)
    assert_frozen()
    if not gates_pass(best_score):
        raise RuntimeError(f"Baseline failed a release gate. See {baseline_dir}.")
    if ref.returncode != 0:
        git(args.repo, "update-ref", BEST_REF, best, "0" * len(best))
    if args.baseline_only:
        print(f"Passing baseline: {best}. Metrics: {baseline_dir / 'baseline.json'}", flush=True)
        return
    failures = 0
    rounds = 0
    while not stop.exists() and (args.max_rounds == 0 or rounds < args.max_rounds):
        assert_frozen()
        run = uuid.uuid4().hex[:12]
        session = state / run
        session.mkdir()
        started = time.monotonic()
        candidate, status = candidate_commit(args, state, session, best, best_score)
        rounds += 1
        if stop.exists():
            record(state, run=run, status="manual_stop", baseline=best)
            break
        if candidate is None:
            failures = failures + 1 if status.startswith(("agent_", "codex_")) else 0
            record(state, run=run, status=status, baseline=best)
            if failures >= 5:
                raise RuntimeError(f"Five consecutive Codex failures. Inspect {session / 'codex.log'}.")
            wait_for_stop(stop, min(600, 15 * 2 ** failures) if failures else 5)
            continue
        failures = 0
        try:
            score = evaluator_score(args, session, "candidate", candidate, digest)
            assert_frozen()
            status = acceptance(best_score, score)
            if stop.exists():
                status = "manual_stop"
        except (ValueError, RuntimeError, subprocess.TimeoutExpired, OSError) as error:
            record(state, run=run, status="evaluator_blocked", baseline=best,
                   candidate=candidate, error=str(error))
            raise
        baseline = best
        if status == "accepted":
            git(args.repo, "update-ref", BEST_REF, candidate, best)
            best, best_score = candidate, score
        summary = session / "agent-summary.md"
        record(state, run=run, status=status, baseline=baseline,
               candidate=candidate, best=best, metrics=score,
               elapsed_seconds=round(time.monotonic() - started, 2),
               hypothesis=summary.read_text(encoding="utf-8-sig")[:1800]
               if summary.is_file() else "")
        wait_for_stop(stop, 5)
    print(f"Best candidate: {best} ({BEST_REF})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("repo", "state", "evaluator", "freeze", "prompt"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--allow", action="append", required=True,
                        help="Allowed source directory prefix, for example src/. Repeat as needed.")
    parser.add_argument("--codex", default=(shutil.which("codex.cmd")
                        or shutil.which("codex.exe") or shutil.which("codex") or "codex"))
    parser.add_argument("--max-rounds", type=int, default=0)
    parser.add_argument("--baseline-only", action="store_true",
                        help="Verify and pin the committed baseline without starting Codex.")
    parser.add_argument("--agent-timeout", type=int, default=900)
    parser.add_argument("--eval-timeout", type=int, default=300)
    args = parser.parse_args()
    for field in ("repo", "state", "evaluator", "freeze", "prompt"):
        setattr(args, field, getattr(args, field).resolve())
    if args.max_rounds < 0 or min(args.agent_timeout, args.eval_timeout) <= 0:
        parser.error("Use nonnegative rounds and positive timeouts.")
    if any(not value.endswith("/") or value.startswith(("/", ".")) or ".." in value
           for value in args.allow):
        parser.error("Each allowed prefix must be a relative directory such as src/.")
    if git(args.repo, "status", "--porcelain", "--untracked-files=all"):
        parser.error("Commit the baseline and make the main checkout clean first.")
    for path in (args.state, args.evaluator, args.freeze):
        if path.is_relative_to(args.repo):
            parser.error("Keep supervisor state, evaluator, and freeze manifest outside the repo.")
    args.state.mkdir(parents=True, exist_ok=True)
    try:
        with lock_state(args.state):
            optimize(args)
    except KeyboardInterrupt:
        print(f"Stopped. Last accepted result: {BEST_REF}", flush=True)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
