"""One device queue for project tasks and explicitly scheduled agent snapshots."""
import asyncio
import json
import time
from contextlib import aclosing
from datetime import datetime, timedelta

from fastapi import HTTPException

from .activity import record_background
from .library import answer
from .retrieval import ProjectView
from .vault import Answer, Schedule, Vault, find
from .workflows import WorkflowRequest, run_workflow


class RunFailed(Exception):
    """A message safe to display in the schedules panel."""


def advance(schedule: Schedule, now: float):
    if schedule.repeat == "once":
        schedule.enabled = False
        schedule.completed = True
        return
    # Keep local wall time across DST changes. Skip missed repeats after sleep.
    due = datetime.fromtimestamp(schedule.due)
    days = 1 if schedule.repeat == "daily" else 7
    periods = max(1, (datetime.fromtimestamp(now) - due).days // days)
    due += timedelta(days=days * periods)
    if due.timestamp() <= now:
        due += timedelta(days=days)
    schedule.due = due.timestamp()


async def _perform(state, pid, job):
    if job.kind == "reminder":
        return Answer(question=job.name, text=job.text)
    async with state.slot:
        if state.stopping or state.model.state != "ready":
            raise RuntimeError("Model busy")
        if job.kind == "ask":
            vault = state.vault
            view = ProjectView(vault, pid, None)
            hits = await view.search(job.text, overview=True)
            result = await answer(state.agent, job.text, hits.passages)
            view.check()
            if result.failed:
                raise RunFailed("No verified project answer. Review the project sources and retry.")
            return result
        request = WorkflowRequest(kind=job.kind, text=job.text)
        result = ""
        finished = False
        async with aclosing(run_workflow(state.agent, request)) as events:
            async for event in events:
                part = json.loads(event)
                if part.get("error"):
                    raise RunFailed("The workflow could not produce a checked draft. Review the source and retry.")
                if part.get("text"):
                    result = part["text"]
                if part.get("done"):
                    finished = True
        if not finished or not result.strip():
            raise RuntimeError("No workflow result")
        return Answer(question=job.name, text=result)


async def _run(state, pid: str, job: Schedule, scheduled: bool):
    vault: Vault = state.vault
    started = time.monotonic()
    revision = vault.data.activity_revision if vault.data else None
    try:
        failure = ""
        try:
            async with asyncio.timeout(900):
                result = await _perform(state, pid, job)
        except RunFailed as exc:
            failure = str(exc)
        except TimeoutError:
            failure = "The task timed out. Try running it again when Fold is idle."
        except Exception:
            failure = "The task stopped before it finished. Check Fold and retry."
        if vault.jobs.get(job.id) is not asyncio.current_task():
            return

        def finish(data):
            current = find(find(data.projects, pid).schedules, job.id)
            now = time.time()
            current.failure = failure
            current.failed_at = now if failure else 0.0
            current.failed_due = scheduled and bool(failure)
            if failure:
                # Keep the last good results. Do not retry every clock tick.
                if scheduled:
                    if current.repeat == "once":
                        current.enabled = current.completed = False
                    else:
                        advance(current, now)
                return
            current.results = [result, *current.results[:4]]
            if scheduled:
                advance(current, now)

        try:
            vault.commit(finish)
            record_background(vault, "failed" if failure else "completed", project=True,
                              action="scheduled_task", intent=job.kind, revision=revision,
                              title="" if job.kind == "reminder" or job.commitment_id else job.name,
                              seconds=time.monotonic() - started)
        except HTTPException:
            # Do not keep running the model after a failed write.
            vault.lock()
    finally:
        if vault.jobs.get(job.id) is asyncio.current_task():
            vault.jobs.pop(job.id)


def start_job(state, pid: str, job: Schedule, *, scheduled=False, retry=False):
    vault: Vault = state.vault
    if job.id in vault.jobs:
        raise HTTPException(409, "That task is already running.")
    if retry and not job.failure:
        raise HTTPException(409, "This failed run has already been handled.")
    # A retry of a failed one-time occurrence consumes that occurrence.
    # A recurring schedule already moved forward when it failed.
    if retry and job.failed_due and job.repeat == "once":
        scheduled = True
    elif job.enabled and job.due <= time.time():
        scheduled = True
    task = asyncio.create_task(_run(state, pid, job, scheduled))
    vault.jobs[job.id] = task


def cancel_job(vault, key):
    vault.agent_progress.pop(key, None)
    task = vault.jobs.pop(key, None)
    if task:
        task.cancel()


def tick(state):
    vault: Vault = state.vault
    vault.expire()
    if not vault.data or state.stopping:
        return
    now = time.time()
    if vault.data.agent_schedules and not vault.jobs:
        from .agent_jobs import tick_agents
        tick_agents(state, now)
        if not vault.data:
            return
    for project in vault.data.projects:
        for job in project.schedules:
            if job.enabled and job.due <= now and job.id not in vault.jobs:
                # Reminders can arrive during generation. Queue one scheduled AI job at a time.
                if job.kind == "reminder" or (not vault.jobs and state.model.state == "ready" and not state.slot.locked()):
                    start_job(state, project.id, job, scheduled=True)


async def run_clock(state):
    while not state.stopping:
        await asyncio.sleep(3)
        tick(state)
