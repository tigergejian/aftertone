from pathlib import Path
from threading import Lock
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile


PROJECT = Path(__file__).resolve().parent
SOURCE = PROJECT / "native_save.swift"
RUNTIME = PROJECT / ".runtime"
APP = RUNTIME / "Aftertone Save.app"
EXECUTABLE = APP / "Contents" / "MacOS" / "AftertoneSave"
BUILD_HASH = RUNTIME / "native-save.sha256"
BUILD_LOCK = Lock()
DIALOG_LOCK = Lock()
PROCESS_LOCK = Lock()
ACTIVE_PROCESS = None
STOPPING = False
BUNDLED_EXECUTABLE = PROJECT / "native" / "AftertoneSave"


def native_save_available():
    # A packaged app already contains its helper and does not need a compiler
    if getattr(sys, "frozen", False):
        return sys.platform == "darwin" and BUNDLED_EXECUTABLE.is_file()
    # This local helper uses the macOS Save panel and Apple's Swift compiler
    return sys.platform == "darwin" and SOURCE.is_file() and (
        EXECUTABLE.is_file() or shutil.which("swiftc") is not None
    )


def prepare_native_save():
    if getattr(sys, "frozen", False):
        if not BUNDLED_EXECUTABLE.is_file():
            raise ValueError("The bundled Save dialog is missing. Rebuild Aftertone.")
        return BUNDLED_EXECUTABLE

    # Compile once, then reuse the helper until its source changes
    if not native_save_available():
        raise ValueError("The native Save dialog is available on macOS with Swift installed.")
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    with BUILD_LOCK:
        if EXECUTABLE.is_file() and BUILD_HASH.is_file():
            if BUILD_HASH.read_text().strip() == source_hash:
                return EXECUTABLE

        compiler = shutil.which("swiftc")
        if compiler is None:
            raise ValueError("Install Apple's command line tools to build the Save dialog.")
        RUNTIME.mkdir(exist_ok=True)
        EXECUTABLE.parent.mkdir(parents=True, exist_ok=True)

        # Build away from the active executable so a failed compile cannot replace it
        with tempfile.TemporaryDirectory(prefix="save-build-", dir=RUNTIME) as folder:
            candidate = Path(folder) / "AftertoneSave"
            compiled = subprocess.run(
                [compiler, str(SOURCE), "-o", str(candidate),
                 "-module-cache-path", str(RUNTIME / "swift-cache")],
                capture_output=True, text=True, timeout=120,
            )
            if compiled.returncode != 0:
                raise ValueError("The native Save dialog could not be built.")
            os.replace(candidate, EXECUTABLE)

        # A small app bundle gives macOS a stable name for the Save panel
        info = {
            "CFBundleExecutable": "AftertoneSave",
            "CFBundleIdentifier": "local.aftertone.save",
            "CFBundleName": "Aftertone Save",
            "CFBundleDisplayName": "Aftertone Save",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": "1",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        }
        with (APP / "Contents" / "Info.plist").open("wb") as file:
            plistlib.dump(info, file)
        BUILD_HASH.write_text(source_hash + "\n")
    return EXECUTABLE


def save_with_dialog(source_path, suggested_name, file_format):
    global ACTIVE_PROCESS
    # The browser cannot supply a destination path; only the macOS panel chooses it
    if file_format not in ("png", "jpg", "webp"):
        raise ValueError("Choose PNG, JPG or WebP for export.")
    source = Path(source_path).resolve()
    if not source.is_file():
        raise ValueError("The prepared image is unavailable.")
    name = Path(suggested_name).name
    name = "".join(character for character in name if ord(character) >= 32)
    request = {"source": str(source), "name": name, "format": file_format}
    executable = prepare_native_save()

    # Keep multiple clicks or browser windows from opening competing Save panels
    with DIALOG_LOCK:
        try:
            with PROCESS_LOCK:
                if STOPPING:
                    return {"saved": False, "cancelled": True}
                process = subprocess.Popen(
                    [str(executable)], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                ACTIVE_PROCESS = process
            output, _ = process.communicate(json.dumps(request, ensure_ascii=False), timeout=900)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise ValueError("The Save dialog timed out. Please try again.") from error
        finally:
            with PROCESS_LOCK:
                ACTIVE_PROCESS = None
    try:
        result = json.loads(output)
    except (ValueError, TypeError) as error:
        raise ValueError("The native Save dialog could not be opened.") from error
    if not isinstance(result, dict):
        raise ValueError("The Save dialog returned an invalid result.")
    if process.returncode != 0 or result.get("error"):
        raise ValueError(result.get("error", "The image could not be saved."))
    if result.get("cancelled") is True:
        return {"saved": False, "cancelled": True}
    if result.get("saved") is not True or not isinstance(result.get("path"), str):
        raise ValueError("The Save dialog returned an invalid result.")
    return {"saved": True, "cancelled": False, "path": result["path"]}


def close_native_save():
    global STOPPING
    # Do not leave a separate Save panel running after the desktop window closes
    with PROCESS_LOCK:
        STOPPING = True
        process = ACTIVE_PROCESS
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
