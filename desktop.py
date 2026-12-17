from pathlib import Path
from threading import Lock, Thread
import logging
import sys

import webview

from native_save import close_native_save
from server import EditorServer


def main():
    # Finder does not provide a terminal, so keep startup errors in a local log
    log_folder = Path.home() / "Library" / "Logs" / "Aftertone"
    log_folder.mkdir(parents=True, exist_ok=True)
    log_path = log_folder / "aftertone.log"
    mode = "w" if log_path.exists() and log_path.stat().st_size > 1_000_000 else "a"
    with log_path.open(mode, buffering=1) as log_file:
        original_stdout, original_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = log_file
        try:
            run_editor()
        except Exception:
            logging.exception("Aftertone could not finish running.")
            raise
        finally:
            sys.stdout, sys.stderr = original_stdout, original_stderr


def run_editor():
    # Let macOS choose a free port; the browser version can stay open separately
    server = EditorServer(("127.0.0.1", 0))
    worker = Thread(target=server.serve_forever, name="Aftertone server", daemon=True)
    worker.start()
    cleanup_lock = Lock()
    stopped = False

    def cleanup():
        nonlocal stopped
        with cleanup_lock:
            if stopped:
                return
            stopped = True
            close_native_save()
            server.shutdown()
            worker.join(timeout=5)
            server.server_close()
            print("Aftertone stopped; temporary session files removed.", flush=True)

    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Aftertone started: {url}", flush=True)
    print(f"Session folder: {server.folder}", flush=True)
    try:
        # The existing page runs inside macOS WebKit instead of a browser tab
        webview.settings["ALLOW_DOWNLOADS"] = True
        window = webview.create_window(
            "Aftertone", url, width=1280, height=820,
            min_size=(900, 640), background_color="#000000",
        )
        # Cmd+Q can terminate Cocoa directly, so clean up before it closes
        window.events.closing += cleanup
        # Cocoa needs its window loop on the main thread
        webview.start(gui="cocoa", private_mode=True)
    finally:
        # Closing the window also closes Save panels, the server and session files
        cleanup()


if __name__ == "__main__":
    main()
