"""Killable stage workers and stable diagnostics for the claim orchestrator."""

import multiprocessing
from dataclasses import dataclass


TIMEOUTS = {"intake": 12, "form": 8, "repair_quote": 12, "damage_image": 12,
            "audit": 8, "policy_retrieval": 8, "arbiter": 8, "release": 8}
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class StageResult:
    stage: str
    attempts: int
    value: object = None
    code: str | None = None
    detail: str | None = None

    def diagnostic(self):
        result = {"stage": self.stage, "attempts": self.attempts, "status": "failed" if self.code else "ok"}
        if self.code:
            result.update(code=self.code, detail=self.detail)
        return result


def worker(connection):
    with connection:
        while True:
            try:
                request = connection.recv()
            except EOFError:
                return
            if request is None:
                return
            function, arguments = request
            try:
                result = (function(*arguments), None, None)
            except ValueError as error:
                result = (None, "invalid_input", str(error))
            except Exception as error:
                result = (None, "stage_error", f"{type(error).__name__}: {error}")
            connection.send(result)


class StageWorker:
    """Each worker is reused across stages and restarted after a failed attempt."""

    def __init__(self, timeouts=None):
        self.timeouts = {**TIMEOUTS, **(timeouts or {})}
        self.connection = self.process = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def start(self):
        context = multiprocessing.get_context("spawn")
        self.connection, child = context.Pipe()
        self.process = context.Process(target=worker, args=(child,), daemon=True)
        try:
            self.process.start()
        finally:
            child.close()

    def close(self, abrupt=False):
        if self.connection:
            self.connection.close()
            self.connection = None
        process, self.process = self.process, None
        if process is None or process.pid is None:
            return
        if abrupt and process.is_alive():
            process.terminate()
        process.join(timeout=0.25)
        if process.is_alive():
            process.kill()
            process.join()
        process.close()

    def run(self, stage, function, *arguments):
        timeout = self.timeouts[stage]
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                if self.connection is None:
                    self.start()
                self.connection.send((function, arguments))
                if self.connection.poll(timeout):
                    value, code, detail = self.connection.recv()
                else:
                    value, code, detail = None, "stage_timeout", f"Stage exceeded {timeout:g} seconds"
            except (EOFError, OSError, RuntimeError) as error:
                value, code, detail = None, "stage_error", f"{type(error).__name__}: {error}"
            if code in (None, "invalid_input"):
                return StageResult(stage, attempt, value, code, detail)
            self.close(abrupt=True)
        return StageResult(stage, MAX_ATTEMPTS, value, code, detail)
