"""Desktop execution history is durable and ordered for user inspection."""


def test_desktop_run_events_are_persisted_in_order(tmp_db):
    from app.desktop.runs import append_desktop_run_event, create_desktop_run, get_desktop_run, init_desktop_runs, list_desktop_runs

    init_desktop_runs()
    run = create_desktop_run("revision-1", "grant-1", "launch_application")
    append_desktop_run_event(run["id"], "started", {"application": "firefox"})
    append_desktop_run_event(run["id"], "cancelled", {"reason": "user_requested"})

    saved = get_desktop_run(run["id"])
    assert saved["status"] == "cancelled"
    assert [event["type"] for event in saved["events"]] == ["pending", "started", "cancelled"]
    assert [item["id"] for item in list_desktop_runs()] == [run["id"]]


def test_failed_verification_is_audited_without_falsely_completing_run(tmp_db):
    from app.desktop.runs import append_desktop_run_event, create_desktop_run, get_desktop_run, init_desktop_runs

    init_desktop_runs()
    run = create_desktop_run("revision-1", "grant-1", "launch_application")
    append_desktop_run_event(run["id"], "started", {"application": "firefox"})
    append_desktop_run_event(run["id"], "verification_failed", {
        "verification": {"passed": False, "signal": "process_present", "application": "firefox"},
    })

    saved = get_desktop_run(run["id"])
    assert saved["status"] == "running"
    assert [event["type"] for event in saved["events"]] == [
        "pending", "started", "verification_failed",
    ]
