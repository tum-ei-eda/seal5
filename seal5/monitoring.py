# SPDX-License-Identifier: Apache-2.0
"""Optional stage and pass events for the demo monitor."""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import json
import os
from threading import Lock

_current = ContextVar("seal5_stage", default=None)


class Stage:
    def __init__(self, path, name):
        self.path = path
        self.name = name
        self.detail = None
        self.passes = {}
        self.lock = Lock()

    def publish(self, state="running"):
        event = {"name": self.name, "state": state, "detail": self.detail, "passes": list(self.passes.values())}
        try:
            with open(self.path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(event) + "\n")
        except OSError:
            # Monitoring must not prevent a build, even if the viewer has exited.
            pass

    @contextmanager
    def active_pass(self, name, models):
        key = object()
        with self.lock:
            self.passes[key] = {"name": name, "models": list(models)}
            self.publish()
        try:
            yield
        finally:
            with self.lock:
                del self.passes[key]
                self.publish()


@contextmanager
def stage(name):
    """Report each flow call, including calls made directly through the Python API."""
    path = os.environ.get("SEAL5_STAGE_PROGRESS_FILE")
    if not path:
        yield
        return
    activity = Stage(path, name)
    token = _current.set(activity)
    try:
        activity.publish()
        yield
    except BaseException:
        activity.publish("failed")
        raise
    else:
        activity.publish("finished")
    finally:
        _current.reset(token)


def detail(description):
    activity = _current.get()
    if activity:
        activity.detail = description
        activity.publish()


def current_stage():
    return _current.get()


def active_pass(activity, name, models):
    return activity.active_pass(name, models) if activity else nullcontext()
