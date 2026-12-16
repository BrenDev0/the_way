"""The worker's side of generating: one job per queued node."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from taskiq import TaskiqDepends, TaskiqEvents, TaskiqState

from src.api_keys import credentials as api_keys_credentials
from src.api_keys.domain import Provider
from src.api_keys.sqlalchemy import adapter as api_keys_adapter
from src.core.bucket.ports import BucketStore
from src.core.cryptography.ports import EncryptionService
from src.core.database.sqlalchemy.core import async_session_factory
from src.core.events.ports import EventStream
from src.core.exceptions import ApplicationError
from src.core.fal.client import FalClient, FalError, FalStopped
from src.core.tasks.broker import broker
from src.projects.files import ProjectFiles
from src.projects.sqlalchemy import adapter as projects_adapter
from src.projects.sqlalchemy.store import project_files
from src.worker import dependencies as worker_dependencies

from . import events, generation
from .domain import Canvas, Change, NodeStatus
from .sqlalchemy import leases
from .sqlalchemy.store import SqlCanvasStore

logger = logging.getLogger(__name__)

# How many of one user's nodes generate at once; the rest wait their turn as queued. The
# worker is one process, so this holds per user across it.
PER_USER = 4
_slots: defaultdict[UUID, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(PER_USER))


class _ProjectFilesAdapter:
    def __init__(self, files: ProjectFiles, project) -> None:
        self._files = files
        self._project = project

    async def read(self, file_id: UUID) -> tuple[bytes, str] | None:
        return await self._files.bytes_of(file_id)

    async def write(self, path: str, data: bytes, content_type: str) -> UUID:
        saved = await self._files.write(self._project, path, data, overwrite=True, content_type=content_type)
        return saved.id


async def _set_status(
    session: AsyncSession, stream: EventStream, canvas_id: UUID, node_id: UUID, status: NodeStatus,
    error: str | None = None, outputs=(), only_if: NodeStatus | tuple[NodeStatus, ...] | None = None,
) -> bool:
    """Saves the node's status (and any new takes, the last one selected), commits, then
    publishes. With only_if, changes nothing unless the node is still in that state --
    someone may have stopped it meanwhile."""
    store = SqlCanvasStore(session)
    canvas = await store.lock_canvas(canvas_id)
    graph = await store.load_graph(canvas_id)
    node = next((each for each in graph.nodes if each.id == node_id), None)
    allowed = (only_if,) if isinstance(only_if, NodeStatus) else only_if
    if node is None or (allowed is not None and node.status not in allowed):
        await session.commit()
        return False
    for output in outputs:
        await store.add_output(output)
    changes: dict = {"status": status, "error": error}
    if status != NodeStatus.RUNNING:
        changes["job"] = None
    if outputs:
        changes["selected_output_id"] = outputs[-1].id
    updated = await store.update_node(node_id, changes)
    assert updated is not None
    canvas = await store.update_canvas(canvas_id, {"revision": canvas.revision + 1})
    await session.commit()
    await events.publish(stream, canvas, Change(nodes_upserted=[updated], outputs_added=list(outputs)))
    return True


async def _fal_key(session: AsyncSession, canvas: Canvas, encryption_service: EncryptionService) -> str | None:
    async def list_api_keys_for_user_fn(user_id: UUID):
        return await api_keys_adapter.list_for_user(session, user_id)

    credentials = await api_keys_credentials.load_credentials(
        canvas.owner_id, list_api_keys_for_user_fn, encryption_service
    )
    credential = credentials.get(str(Provider.FAL))
    return credential.secret if credential else None


async def run_node(
    canvas_id: UUID,
    node_id: UUID,
    encryption_service: EncryptionService,
    bucket_store: BucketStore,
    event_stream: EventStream,
    taken_over: bool = False,
) -> None:
    """Runs one queued node. `taken_over`: the sweep already holds it, from a worker that
    stopped -- it may be queued or running, and its fal job may be under way already."""
    async with async_session_factory() as session:
        canvas = await SqlCanvasStore(session).find_canvas(canvas_id)
        if canvas is None:
            return
        owner = canvas.owner_id
        # held by another worker (the sweep took it, or a second delivery), or not queued
        # any more (stopped): nothing to do
        if not taken_over and not await leases.take(session, node_id, WORKER):
            await session.commit()
            return
        await session.commit()

    _held.add(node_id)
    _start_renewing()
    try:
        async with _slots[owner]:
            await _run_held(canvas_id, node_id, encryption_service, bucket_store, event_stream)
    except asyncio.CancelledError:
        # the worker is going down: the node is left held, its hold runs out, and another
        # worker (or this one, restarted) takes it over and collects the job from fal
        _held.discard(node_id)
        raise
    _held.discard(node_id)
    async with async_session_factory() as session:
        await leases.release(session, node_id, WORKER)
        await session.commit()


async def _run_held(
    canvas_id: UUID,
    node_id: UUID,
    encryption_service: EncryptionService,
    bucket_store: BucketStore,
    event_stream: EventStream,
) -> None:
    async with async_session_factory() as session:
        # stopped while it waited for a slot: nothing to do
        if not await _set_status(
            session, event_stream, canvas_id, node_id, NodeStatus.RUNNING,
            only_if=(NodeStatus.QUEUED, NodeStatus.RUNNING),
        ):
            return

    async def should_stop() -> bool:
        async with async_session_factory() as check:
            graph = await SqlCanvasStore(check).load_graph(canvas_id)
            node = next((each for each in graph.nodes if each.id == node_id), None)
            return node is None or node.status != NodeStatus.RUNNING

    async def keep(job: dict[str, Any]) -> None:
        async with async_session_factory() as kept:
            await leases.keep_job(kept, node_id, job)
            await kept.commit()

    async with async_session_factory() as session:
        try:
            store = SqlCanvasStore(session)
            found = await store.find_canvas(canvas_id)
            if found is None:
                return
            canvas = found
            graph = await store.load_graph(canvas_id)
            node = next(each for each in graph.nodes if each.id == node_id)
            if node.job is not None:
                logger.info("Canvas node %s: collecting fal job %s left by a stopped worker", node_id, node.job.get("request_id"))
            key = await _fal_key(session, canvas, encryption_service)
            if key is None:
                raise FalError("no fal key has been set up for this organization -- Xplorers sets keys up")
            project = await projects_adapter.get_project(session, canvas.project_id, canvas.organization_id)
            if project is None:
                raise FalError("the canvas's project is gone")
            files = _ProjectFilesAdapter(
                project_files(session, canvas.organization_id, canvas.owner_id, bucket_store), project
            )
            inputs = generation.Inputs() if node.job is not None else generation.inputs_of(graph, node)
            # nothing is held open on the database while fal works
            await session.commit()
            async with FalClient(key) as fal:
                made = await generation.make(
                    fal, files, canvas, node, inputs, should_stop, job=node.job, on_submitted=keep
                )
            # a job collected twice -- two workers, in a rare overlap -- is saved once
            graph = await store.load_graph(canvas_id)
            request_id = made[0].request_id if made else None
            if request_id and generation.already_saved(graph, node, request_id):
                outputs = []
            else:
                outputs = await generation.save(files, canvas, graph, node, made)
            await session.commit()
        except (FalError, FalStopped, ApplicationError) as exc:
            await session.rollback()
            stopped = isinstance(exc, FalStopped) and str(exc) == "stopped"
            if not stopped:
                logger.warning("Canvas node %s failed: %s", node_id, exc)
                await _set_status(
                    session, event_stream, canvas_id, node_id, NodeStatus.FAILED,
                    error=generation.failure(exc), only_if=NodeStatus.RUNNING,
                )
            return
        except Exception:
            await session.rollback()
            logger.exception("Canvas node %s failed", node_id)
            await _set_status(
                session, event_stream, canvas_id, node_id, NodeStatus.FAILED,
                error=generation.failure(Exception()), only_if=NodeStatus.RUNNING,
            )
            return

        # stopped at the last moment: the takes are kept, the node stays as it was set
        if not await _set_status(
            session, event_stream, canvas_id, node_id, NodeStatus.DONE, outputs=outputs, only_if=NodeStatus.RUNNING
        ) and outputs:
            await _set_status(session, event_stream, canvas_id, node_id, NodeStatus.IDLE, outputs=outputs)


# --- holding nodes, and taking over those of a worker that stopped ---------------------

# this worker process, in the nodes' held_by
WORKER = uuid4()
# the nodes this process is working on (waiting for a slot included), their holds renewed
_held: set[UUID] = set()
_background: set[asyncio.Task[None]] = set()
RENEW_SECONDS = leases.LEASE.total_seconds() / 3
SWEEP_SECONDS = 60.0


def _start_renewing() -> None:
    if not any(task.get_name() == "canvas-renew" for task in _background):
        _spawn(_renew_forever(), "canvas-renew")


def _spawn(coroutine, name: str) -> None:
    task = asyncio.create_task(coroutine, name=name)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _renew_forever() -> None:
    while True:
        await asyncio.sleep(RENEW_SECONDS)
        try:
            async with async_session_factory() as session:
                await leases.renew(session, WORKER, set(_held))
                await session.commit()
        except Exception:  # a missed renewal is retried; the hold lasts three of them
            logger.warning("Could not renew the hold on canvas nodes", exc_info=True)


async def sweep(encryption_service: EncryptionService, bucket_store: BucketStore, event_stream: EventStream) -> int:
    """Takes over nodes left by a worker that stopped, and runs them here. How many."""
    async with async_session_factory() as session:
        taken = await leases.take_abandoned(session, WORKER)
        await session.commit()
    for canvas_id, node_id in taken:
        logger.info("Canvas node %s: taken over from a stopped worker", node_id)
        _spawn(
            run_node(canvas_id, node_id, encryption_service, bucket_store, event_stream, taken_over=True),
            f"canvas-node-{node_id}",
        )
    return len(taken)


async def _sweep_forever(services: Callable[[], tuple[EncryptionService, BucketStore, EventStream] | None]) -> None:
    while True:
        await asyncio.sleep(SWEEP_SECONDS)
        found = services()
        if found is None:
            continue
        try:
            await sweep(*found)
        except Exception:
            logger.warning("The sweep for abandoned canvas nodes failed", exc_info=True)


@broker.on_event(TaskiqEvents.WORKER_STARTUP)
async def _start_sweeping(_state: TaskiqState) -> None:
    """Every worker sweeps: so a node left by a crash is picked up within a couple of
    minutes, by whichever worker is still up -- or by the one that restarts."""
    if not broker.is_worker_process:
        return

    def services() -> tuple[EncryptionService, BucketStore, EventStream] | None:
        # the app's services, once taskiq_fastapi has started it in this worker
        make_request = broker.dependency_overrides.get(Request)
        if make_request is None:
            return None
        request = make_request()
        return (
            worker_dependencies.get_encryption_service(request),
            worker_dependencies.get_bucket_store(request),
            worker_dependencies.get_event_stream(request),
        )

    _spawn(_sweep_forever(services), "canvas-sweep")


@broker.task
async def run_canvas_node(
    canvas_id: UUID,
    node_id: UUID,
    encryption_service: Annotated[EncryptionService, TaskiqDepends(worker_dependencies.get_encryption_service)],
    bucket_store: Annotated[BucketStore, TaskiqDepends(worker_dependencies.get_bucket_store)],
    event_stream: Annotated[EventStream, TaskiqDepends(worker_dependencies.get_event_stream)],
) -> None:
    await run_node(canvas_id, node_id, encryption_service, bucket_store, event_stream)


async def enqueue(canvas_id: UUID, node_ids: list[UUID]) -> None:
    """One job per node; call after the queued status is committed."""
    for node_id in node_ids:
        await run_canvas_node.kiq(canvas_id, node_id)  # type: ignore[call-overload]
