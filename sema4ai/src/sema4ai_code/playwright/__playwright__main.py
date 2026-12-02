"""
Helper main which starts the playwright record
"""

import errno
import os
import subprocess
import sys

try:
    import sema4ai_code
except ImportError:
    # Automatically add it to the path if __main__ is being executed.
    sys.path.append(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    )
    import sema4ai_code  # @UnusedImport
sema4ai_code.import_robocorp_ls_core()


# After `playwright codegen` exits, how long to wait for the rest of its output.
# The output only ends when every process holding the pipe closes it, and a
# process started by codegen (i.e.: the playwright node driver) may outlive it.
READ_OUTPUT_AFTER_EXIT_TIMEOUT = 5


class InstallError(RuntimeError):
    """Error encountered during browser install"""


class RecordingError(RuntimeError):
    """Error encountered during playwright recording"""


def _stdin_write(process, input):
    if input:
        try:
            process.stdin.write(input)
        except BrokenPipeError:
            pass  # communicate() must ignore broken pipe errors.
        except ValueError:
            pass  # communicate() must ignore broken closed pipes
        except OSError as exc:
            if exc.errno == errno.EINVAL:
                # bpo-19612, bpo-30418: On Windows, stdin.write() fails
                # with EINVAL if the child process exited or if the child
                # process is still running but closed the pipe.
                pass
            else:
                raise

    try:
        process.stdin.close()
    except BrokenPipeError:
        pass  # communicate() must ignore broken pipe errors.
    except ValueError:
        pass  # communicate() must ignore broken closed pipes
    except OSError as exc:
        if exc.errno == errno.EINVAL:
            pass
        else:
            raise


def run_playwright_in_thread(launched_event):
    from concurrent.futures import Future
    from threading import Timer

    def mark_run_playwright_as_started():
        launched_event.set()
        print("Playwright recorder started.", flush=True)

    launched_event_timer = Timer(8, mark_run_playwright_as_started)
    future = Future()

    def in_thread():
        from sema4ai_code.playwright.robocorp_browser._engines import (
            browsers_path,
        )

        full_output = []
        process = None
        try:
            target_html = os.path.join(
                os.path.dirname(__file__), "playwright_template.html"
            )

            cmd = [
                sys.executable,
                "-m",
                "playwright",
                "codegen",
                target_html,
            ]
            env = dict(os.environ)
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_path())
            env["DEBUG"] = "pw:browser"

            process = subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )

            # Not sure why, but (just when running in VSCode) something as:
            # launching sys.executable actually got stuck unless a \n was written
            # (even if stdin was closed it wasn't enough).
            # -- note: this may be particular to my machine (fabioz), but it
            # may also be related to VSCode + Windows 11 + Windows Defender + python
            _stdin_write(process, b"\n")

            # Read stdout in a separate thread so it can't deadlock on a full
            # pipe buffer while we wait for the process to finish, and so we
            # actually have output to report if it fails.
            def _read_stdout():
                try:
                    for line in iter(process.stdout.readline, b""):
                        full_output.append(line.decode(errors="replace"))
                except Exception:
                    pass

            stdout_reader = threading.Thread(target=_read_stdout, daemon=True)
            stdout_reader.name = "Read Playwright Stdout Thread"
            stdout_reader.start()

            # launch event timer -> it will release the lock on the launch event
            launched_event_timer.start()

            # wait for playwright process to finish
            returncode = process.wait()
            # Don't wait forever for a process which outlived codegen: report
            # the output read so far (the reader is a daemon thread).
            stdout_reader.join(timeout=READ_OUTPUT_AFTER_EXIT_TIMEOUT)

            if returncode != 0:
                future.set_exception(
                    RecordingError(
                        f"Playwright recorder failed. Output: {''.join(full_output)}"
                    )
                )
                launched_event_timer.cancel()
            else:
                future.set_result(returncode)

        except Exception as e:
            launched_event_timer.cancel()
            future.set_exception(e)
        finally:
            # Don't leave codegen running if we got here before it finished
            # (i.e.: an error while starting to read its output).
            if process is not None and process.poll() is None:
                process.kill()
            # If it still wasn't set, set it now.
            launched_event.set()

    import threading

    t = threading.Thread(target=in_thread)
    t.daemon = True
    t.name = "Run Playwright Thread"
    t.start()
    return future


def launch_playwright() -> None:
    import threading

    launched_event = threading.Event()

    future = run_playwright_in_thread(launched_event)

    # Wait for the browser to be launched to print the monitored string ("Playwright recorder started.")
    print("Waiting...", flush=True)
    launched_event.wait()

    if future.exception() is None:
        # Note: This string is being monitored, so, if it's renamed it
        # must also be renamed in `sema4ai_code.playwright._Playwright._launch_playwright_recorder`.
        print("Playwright recorder started. If not already triggered.", flush=True)

    # Now, wait for the process to finish (either with the result or exception).
    returncode = future.result()
    print(f"Playwright recorder finished. returncode: {returncode}", flush=True)


def launch() -> None:
    from sema4ai_code.playwright.robocorp_browser._engines import (
        BrowserEngine,
        install_browser,
    )

    try:
        launch_playwright()
    except Exception as e:
        print(f"Failed opening recorder:", flush=True)
        # using correct representation as it seems that playwright outputs strange characters
        sys.stdout.buffer.write(f"{e}\n".encode(sys.stdout.encoding, "replace"))
        sys.stdout.flush()
        # attempt to install browsers & drivers (the recorder is launched
        # without a channel, so, it uses the Chromium bundled with playwright).
        print(
            "Installing Chromium for the Playwright Recorder. "
            "This can take a few minutes...",
            flush=True,
        )
        install_browser(BrowserEngine.CHROMIUM)
        # attempt to launch playwright again
        launch_playwright()


if __name__ == "__main__":
    # Import playwright just to make sure it's in the env (otherwise we can't
    # really do anything).
    import playwright

    print("Opening playwright recorder...", flush=True)
    launch()
