"""Background jobs (a data pull) the pages start and then poll.

One process, a few long jobs at a time — a dict and a thread each is enough.
"""

import contextvars
import threading
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional

RUNNING = "running"
DONE = "done"
FAILED = "failed"


@dataclass
class Job:
    id: str
    tool: str
    label: str
    status: str = RUNNING
    stage: str = ""
    done: int = 0
    total: int = 0
    message: str = ""
    result: Any = None
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    finished_at: Optional[str] = None

    def progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        self.stage, self.done, self.total = stage, done, total

    def as_dict(self) -> dict:
        return {
            "id": self.id, "tool": self.tool, "label": self.label, "status": self.status,
            "stage": self.stage, "done": self.done, "total": self.total,
            "message": self.message, "result": self.result,
            "started_at": self.started_at, "finished_at": self.finished_at,
        }


_jobs: dict[str, Job] = {}
_lock = threading.Lock()


def start(tool: str, label: str, work: Callable[[Job], Any]) -> Job:
    """Run `work(job)` in a thread. Its return value becomes `job.result`;
    an exception's message becomes `job.message` and the job fails. The
    thread keeps the caller's context, so its messages are in the language
    of the page that started it."""
    job = Job(id=uuid.uuid4().hex[:12], tool=tool, label=label)
    with _lock:
        _jobs[job.id] = job

    def run() -> None:
        try:
            job.result = work(job)
            job.status = DONE
        except Exception as exc:  # shown to the person who started it
            job.status = FAILED
            job.message = str(exc) or exc.__class__.__name__
            traceback.print_exc()
        finally:
            job.finished_at = datetime.now().isoformat(timespec="seconds")

    context = contextvars.copy_context()
    threading.Thread(target=lambda: context.run(run), daemon=True).start()
    return job


def get(job_id: str) -> Optional[Job]:
    return _jobs.get(job_id)


def running(tool: str) -> Optional[Job]:
    """The tool's job still in progress, if any — one pull at a time."""
    return next((j for j in _jobs.values() if j.tool == tool and j.status == RUNNING), None)
