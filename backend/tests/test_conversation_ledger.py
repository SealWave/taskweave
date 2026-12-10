"""The user-visible conversation ledger must preserve order and provenance."""

import pytest


def test_agent_and_user_events_are_ordered(tmp_db):
    from app.workflows.ledger import append_event, init_ledger_table, list_events

    init_ledger_table()
    append_event("pipeline", "p1", "inference", "message", {"text": "draft"})
    append_event("pipeline", "p1", "user", "correction", {"text": "approved edit"})
    events = list_events("pipeline", "p1")
    assert [item["actor"] for item in events] == ["inference", "user"]
    assert events[0]["seq"] < events[1]["seq"]
    assert [item["payload"]["text"] for item in events] == ["draft", "approved edit"]
    assert list_events("pipeline", "another") == []


def test_credential_shaped_fields_are_rejected_nested(tmp_db):
    from app.workflows.ledger import append_event, init_ledger_table, list_events

    init_ledger_table()
    with pytest.raises(ValueError, match="secret"):
        append_event("pipeline", "p1", "agent", "message", {
            "tool": {"apiKey": "do-not-store"},
        })
    assert list_events("pipeline", "p1") == []


def test_credential_like_values_are_redacted_with_paths(tmp_db, monkeypatch):
    from app.workflows.ledger import append_event, init_ledger_table, list_events

    init_ledger_table()
    monkeypatch.setenv("OPENAI_API_KEY", "configured-secret-value")
    event = append_event("pipeline", "p1", "agent", "message", {
        "text": "Use Bearer abcdefghijklmnop and configured-secret-value",
        "nested": ["sk-abcdefghijklmnopqrstuv"],
    })
    assert "abcdefghijklmnop" not in str(event)
    assert "configured-secret-value" not in str(event)
    assert event["payload"]["redacted_fields"] == ["$.text", "$.nested[0]"]
    assert "[redacted bearer]" in event["payload"]["text"]
    assert list_events("pipeline", "p1")[0]["payload"] == event["payload"]


def test_conversation_http_read(tmp_db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.workflows.ledger import append_event, init_ledger_table

    init_ledger_table()
    append_event("pipeline", "p1", "inference", "message", {"text": "draft"})
    result = TestClient(app).get("/api/conversations/pipeline/p1")
    assert result.status_code == 200
    assert result.json()["events"][0]["payload"] == {"text": "draft"}
