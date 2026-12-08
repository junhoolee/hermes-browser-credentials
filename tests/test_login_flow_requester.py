"""Who called (criterion 2-6): ``BrowserCredentials.requester`` names the cron job when a scheduled run is calling."""

from __future__ import annotations

from dataclasses import dataclass

from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx


@dataclass(frozen=True)
class FakeCronExecution:
    job_id: str
    job_name: str
    execution_id: str = "exec-1"


class CronCtx(FakeCtx):
    def __init__(self, execution):
        super().__init__("default")
        self._execution = execution

    def current_cron_execution(self):
        return self._execution


def test_requester_names_the_cron_job_of_a_scheduled_run():
    svc = BrowserCredentials(CronCtx(FakeCronExecution("job-123", "example-nightly-check")))
    req = svc.requester("agent")
    assert req["cron"] == {"id": "job-123", "name": "example-nightly-check"}
    assert req["type"] == "agent" and req["profile"] == "default"


def test_requester_has_no_cron_outside_a_scheduled_run():
    svc = BrowserCredentials(CronCtx(None))
    assert "cron" not in svc.requester("agent")


def test_requester_skips_cron_on_a_core_without_the_api():
    svc = BrowserCredentials(FakeCtx("default"))  # FakeCtx has no current_cron_execution
    assert "cron" not in svc.requester("agent")


def test_requester_survives_a_failing_cron_lookup():
    class Broken(FakeCtx):
        def current_cron_execution(self):
            raise RuntimeError("boom")

    assert "cron" not in BrowserCredentials(Broken("default")).requester("agent")
