"""Backend startup invokes durable run recovery before starting its pollers."""

import asyncio
import threading


def test_startup_recovers_agent_and_workflow_runs_before_background_tasks(monkeypatch):
    from app import main
    from app.ai import runs as agent_runs
    from app.workflows import runner

    events = []
    monkeypatch.setattr(main, "init_db", lambda: events.append("database"))
    monkeypatch.setattr(agent_runs, "recover_expired_agent_runs",
                        lambda: events.append("agents") or [])
    monkeypatch.setattr(runner, "recover_expired_workflow_runs",
                        lambda: events.append("workflows") or [])

    def record_task(coroutine):
        coroutine.close()
        events.append("poller")
        return None

    monkeypatch.setattr(main.asyncio, "create_task", record_task)
    asyncio.run(main.startup_event())

    assert events[0] == "database"
    assert set(events[1:3]) == {"agents", "workflows"}
    assert events[3:] == ["poller", "poller", "poller"]


def test_ingestion_does_not_block_health_requests(monkeypatch):
    """A model call may outlast Electron's startup deadline; health must still respond."""
    import httpx
    from app import main

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow_ingestion():
        started.set()
        release.wait(timeout=2)
        finished.set()
        return []

    monkeypatch.setattr(main, "process_all_unprocessed_sessions", slow_ingestion)

    async def scenario():
        poller = asyncio.create_task(main.poll_pipeline_ingestion())
        try:
            assert await asyncio.to_thread(started.wait, 3)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app), base_url="http://test"
            ) as client:
                response = await client.get("/")
            assert response.status_code == 200
            assert not finished.is_set(), "Health was blocked until ingestion finished"
        finally:
            release.set()
            poller.cancel()
            await asyncio.gather(poller, return_exceptions=True)

    asyncio.run(scenario())
