"""Synthetic test doubles; no account data or network."""
import copy
from datetime import datetime, timezone

from stepik_solver.integrations.stepik import APIError

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
DAY = NOW.date().isoformat()


def task(sid=1, kind="choice"):
    return {"id": sid, "block": {"name": kind, "text": "Question"}, "progress": {"is_passed": False}}


class FakeApi:
    def __init__(self, statuses=("correct",)):
        self.tasks = [task(i + 1) for i in range(len(statuses))]
        self.statuses = statuses
        self.sent, self.rows, self.created = [], {}, []
        self.solved, self.old = set(), set()
        self.notices = []
        self.timeout_after_write = self.progress_delay = self.verdict_delay = False
        self.server_time, self.score = NOW.isoformat(), "1"

    def identity(self):
        return 42

    def courses(self):
        return [{"id": 5}]

    def steps(self, courses):
        for item in self.tasks:
            yield copy.deepcopy(item), courses[0]

    def step(self, sid):
        value = copy.deepcopy(self.tasks[sid - 1])
        if sid in self.solved and not self.progress_delay:
            value["progress"] = {"is_passed": True}
        return value

    def correct_history(self, sid):
        return [{"id": 999, "status": "correct"}] if sid in self.old else []

    def create_attempt(self, sid):
        self.created.append(sid)
        return {"id": sid * 10, "step": sid, "user": 42,
                "dataset": {"options": ["A", "B"], "is_multiple_choice": False}}

    def submit(self, aid, reply):
        sid = aid // 10
        self.sent.append((aid, reply))
        self.rows[aid] = {"id": aid + 1, "attempt": aid, "reply": reply,
                          "status": self.statuses[sid - 1], "score": self.score, "time": self.server_time}
        if self.statuses[sid - 1] == "correct":
            self.solved.add(sid)
        if self.timeout_after_write:
            raise APIError("stepik_transport")
        return aid + 1

    def verdict(self, subid):
        if self.verdict_delay:
            raise APIError("verdict_timeout")
        return self.rows[subid - 1]

    def attempt_submissions(self, aid):
        return [self.rows[aid]] if aid in self.rows else []


class FakeSolver:
    def solve(self, step, attempt):
        return {"choices": [True, False]}


class ProofApi(FakeApi):
    def existing_attempt(self, aid, sid):
        if aid != sid * 10:
            raise ValueError("wrong_attempt")
        return {"id": aid, "user": 42, "step": sid}
