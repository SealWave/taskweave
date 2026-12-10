"""Desktop outcome checks use bounded read-only process evidence."""

from pathlib import Path
from types import SimpleNamespace


def test_linux_firefox_process_verification_reads_only_process_names(tmp_path):
    from app.desktop.verify import verify_application_process

    (tmp_path / "12").mkdir(); (tmp_path / "12" / "comm").write_text("firefox\n")
    (tmp_path / "not-a-pid").mkdir()

    result = verify_application_process("firefox", system="Linux", proc_root=tmp_path)

    assert result == {"passed": True, "signal": "process_present", "application": "firefox"}


def test_windows_firefox_process_verification_uses_fixed_tasklist_query():
    from app.desktop.verify import verify_application_process

    calls = []
    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(stdout='"firefox.exe","1024","Console","1","120,000 K"\n')

    result = verify_application_process("firefox", system="Windows", runner=runner)

    assert result["passed"] is True
    assert calls[0][0] == ["tasklist", "/FI", "IMAGENAME eq firefox.exe", "/FO", "CSV", "/NH"]
    assert calls[0][1]["timeout"] == 5


def test_application_verifier_rejects_unlisted_applications():
    import pytest
    from app.desktop.verify import verify_application_process

    with pytest.raises(ValueError, match="Only Firefox"):
        verify_application_process("terminal", system="Linux", proc_root=Path("/proc"))

