"""A model that cannot be reached mid-run must not cost the run: the worker waits and goes on from
the same step, and when it still cannot, parks the run to be resumed."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeLLM

from src.background import config, jobs
from src.background import use_cases as background_use_cases
from src.core.agents.runner import Stopped
from src.core.llm.domain import LLMUnavailable, UnavailableReason


def limited(seconds=None):
    return LLMUnavailable(UnavailableReason.RATE_LIMIT, "Rate limit reached for gpt-5.4", seconds)


@pytest.fixture
def worker(monkeypatch):
    waited = []

    async def wait(seconds, should_stop):
        waited.append(seconds)
        return bool(should_stop and await should_stop())

    async def nothing(*args, **kwargs):
        return ""

    async def produced(files, task):
        return "Files in .the_way/tasks/x: informe.md."

    monkeypatch.setattr(jobs, "_wait", wait)
    monkeypatch.setattr(jobs, "server_tools", lambda context: {})
    monkeypatch.setattr(jobs, "knowledge_context", nothing)
    monkeypatch.setattr(jobs, "brand_context", nothing)
    monkeypatch.setattr(background_use_cases, "produced", produced)

    def run(llm, should_stop=None):
        async def factory(models, temperature):
            return llm

        context = SimpleNamespace(llm_factory=factory, events=None)
        task = SimpleNamespace(id=uuid4(), instructions="investiga", folder="x-1234")
        return jobs._work(context, None, task, None, None, should_stop)

    return SimpleNamespace(run=run, waited=waited)


async def test_a_rate_limit_is_waited_out_and_the_run_goes_on_from_the_same_step(worker):
    llm = FakeLLM(limited(7), limited(), "RESULT: COMPLETE informe listo")

    outcome = await worker.run(llm)

    assert "informe listo" in outcome
    assert worker.waited == [7, config.LLM_WAIT_SECONDS * 2]
    assert [len(messages) for messages in llm.received] == [2, 2, 2]


async def test_the_wait_grows_but_never_past_the_cap(worker):
    llm = FakeLLM(*[limited() for _ in range(config.LLM_WAIT_ATTEMPTS)], "RESULT: COMPLETE ok")

    await worker.run(llm)

    assert worker.waited == sorted(worker.waited)
    assert max(worker.waited) == config.LLM_WAIT_MAX_SECONDS


async def test_a_run_that_stays_limited_is_parked_with_everything_it_had(worker):
    llm = FakeLLM(*[limited() for _ in range(config.LLM_WAIT_ATTEMPTS + 1)])

    outcome = await worker.run(llm)

    assert isinstance(outcome, jobs.Parked)
    assert len(worker.waited) == config.LLM_WAIT_ATTEMPTS
    assert outcome.error.reason is UnavailableReason.RATE_LIMIT
    assert len(outcome.state.messages) == 2


async def test_no_credit_is_not_waited_for_but_the_run_is_kept(worker):
    llm = FakeLLM(LLMUnavailable(UnavailableReason.QUOTA, "You exceeded your current quota"))

    outcome = await worker.run(llm)

    assert isinstance(outcome, jobs.Parked) and worker.waited == []
    assert outcome.error.reason is UnavailableReason.QUOTA


async def test_a_stop_pressed_while_waiting_ends_the_wait(worker):
    async def stopped():
        return True

    outcome = await worker.run(FakeLLM(limited()), should_stop=stopped)

    assert isinstance(outcome, Stopped) and len(outcome.state.messages) == 2


def test_a_paused_task_says_nothing_is_lost_and_how_to_carry_on():
    text = background_use_cases.paused_result("Files in .the_way/tasks/x: a.md.", "rate_limit", "Rate limit reached")

    assert text.startswith("TASK PAUSED") and "rate_limit: Rate limit reached" in text
    assert "Nothing is lost" in text and "ResumeBackgroundTask" in text and "a.md" in text
    assert not text.startswith(background_use_cases.FAILURE_MARKER)


async def test_a_worker_that_forgot_the_storyboards_music_is_sent_back_once_to_add_it(worker, monkeypatch):
    from src.video import finish

    checked = []

    async def missing(files, folder):
        checked.append(folder)
        return "NOT FINISHED: add the music" if len(checked) == 1 else None

    monkeypatch.setattr(finish, "missing_sound", missing)
    llm = FakeLLM("RESULT: COMPLETE video listo", "RESULT: COMPLETE video listo, con música")

    outcome = await worker.run(llm)

    assert "con música" in outcome and checked == ["tasks/x-1234"]
    assert "NOT FINISHED: add the music" in str(llm.received[1][-1])


async def test_a_worker_is_sent_back_at_most_once(worker, monkeypatch):
    from src.video import finish

    async def missing(files, folder):
        return "NOT FINISHED: add the music"

    monkeypatch.setattr(finish, "missing_sound", missing)
    llm = FakeLLM("RESULT: COMPLETE listo", "RESULT: COMPLETE the user refused the music")

    outcome = await worker.run(llm)

    assert "refused the music" in outcome and len(llm.received) == 2
