def test_launch_installs_chromium_on_failure(monkeypatch):
    from unittest import mock

    from sema4ai_code.playwright import __playwright__main as playwright_main
    from sema4ai_code.playwright.robocorp_browser import _engines
    from sema4ai_code.playwright.robocorp_browser._engines import BrowserEngine

    # Fails in the first launch and works after the browser is installed.
    launch_playwright = mock.Mock(
        side_effect=[playwright_main.RecordingError("Failed"), None]
    )
    install_browser = mock.Mock()
    monkeypatch.setattr(playwright_main, "launch_playwright", launch_playwright)
    monkeypatch.setattr(_engines, "install_browser", install_browser)

    playwright_main.launch()

    # The recorder is launched without a channel (so, it must be Chromium, not Chrome).
    install_browser.assert_called_once_with(BrowserEngine.CHROMIUM)
    assert launch_playwright.call_count == 2


def test_launch_does_not_install_browser_on_success(monkeypatch):
    from unittest import mock

    from sema4ai_code.playwright import __playwright__main as playwright_main
    from sema4ai_code.playwright.robocorp_browser import _engines

    launch_playwright = mock.Mock()
    install_browser = mock.Mock()
    monkeypatch.setattr(playwright_main, "launch_playwright", launch_playwright)
    monkeypatch.setattr(_engines, "install_browser", install_browser)

    playwright_main.launch()

    install_browser.assert_not_called()
    launch_playwright.assert_called_once()


def test_recorder_failure_includes_output(monkeypatch):
    import subprocess
    import sys
    import threading

    import pytest

    from sema4ai_code.playwright import __playwright__main as playwright_main

    popen = subprocess.Popen

    def failing_codegen(cmd, **kwargs):
        # Stands in for `playwright codegen` printing an error and exiting.
        script = "print('Simulated codegen failure'); raise SystemExit(1)"
        return popen([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", failing_codegen)

    future = playwright_main.run_playwright_in_thread(threading.Event())

    with pytest.raises(
        playwright_main.RecordingError, match="Simulated codegen failure"
    ):
        future.result(timeout=60)


def test_recorder_failure_reported_when_a_child_keeps_the_output_open(monkeypatch):
    import os
    import re
    import signal
    import subprocess
    import sys
    import threading
    import time

    import pytest

    from sema4ai_code.playwright import __playwright__main as playwright_main

    popen = subprocess.Popen

    def failing_codegen(cmd, **kwargs):
        # Stands in for `playwright codegen` exiting while a process it started
        # (i.e.: the playwright node driver) still has its stdout open.
        script = (
            "import subprocess, sys\n"
            "child = subprocess.Popen(\n"
            "    [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
            "    stdout=sys.stdout,\n"
            ")\n"
            "print('child pid:', child.pid, flush=True)\n"
            "print('Simulated codegen failure', flush=True)\n"
            "raise SystemExit(1)\n"
        )
        return popen([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", failing_codegen)
    monkeypatch.setattr(playwright_main, "READ_OUTPUT_AFTER_EXIT_TIMEOUT", 1)

    initial_time = time.time()
    future = playwright_main.run_playwright_in_thread(threading.Event())

    with pytest.raises(
        playwright_main.RecordingError, match="Simulated codegen failure"
    ) as exc_info:
        future.result(timeout=30)

    # Reported without waiting for the child to close the output.
    assert time.time() - initial_time < 30

    found = re.search(r"child pid: (\d+)", str(exc_info.value))
    assert found
    os.kill(int(found.group(1)), signal.SIGTERM)
