"""Build the Apple Silicon application without changing the working environment."""

from pathlib import Path
import platform
import shutil
import subprocess
import sys


PROJECT = Path(__file__).resolve().parents[1]
BUILD = PROJECT / ".build"
ENVIRONMENT = BUILD / "venv"
PYTHON = ENVIRONMENT / "bin" / "python"


def run(arguments):
    # Lists keep spaces in folder names safe without using a shell.
    subprocess.run([str(value) for value in arguments], cwd=PROJECT, check=True)


def find_python():
    # Reuse the project's interpreter if available, then try installed versions.
    candidates = [PROJECT / ".venv" / "bin" / "python", sys.executable]
    candidates += [shutil.which(name) for name in ("python3.12", "python3.11", "python3")]
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        result = subprocess.run(
            [str(candidate), "-c", "import sys; print(int(sys.version_info >= (3, 11)))"],
            capture_output=True, text=True,
        )
        if result.returncode == 0 and result.stdout.strip() == "1":
            return candidate
    raise SystemExit("Install Python 3.11 or newer before building Aftertone.")


def main():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SystemExit("This build script targets Apple Silicon Macs.")
    compiler = shutil.which("swiftc")
    if compiler is None:
        raise SystemExit("Install Apple's Command Line Tools with xcode-select --install.")

    BUILD.mkdir(exist_ok=True)
    if not PYTHON.is_file():
        run([find_python(), "-m", "venv", ENVIRONMENT])

    # Keep packaging packages separate from the editor's normal Python environment.
    uv = shutil.which("uv")
    if uv:
        run([uv, "pip", "install", "--python", PYTHON, "-r", "requirements-desktop.txt"])
    else:
        run([PYTHON, "-m", "pip", "install", "-r", "requirements-desktop.txt"])

    # Compile the Save panel now, so another Mac does not need the Swift compiler.
    native = BUILD / "native"
    native.mkdir(exist_ok=True)
    run([
        compiler, PROJECT / "native_save.swift", "-o", native / "AftertoneSave",
        "-target", "arm64-apple-macos14.0", "-module-cache-path", BUILD / "swift-cache",
    ])

    # Convert the existing cat image to the icon format used by Finder and the Dock.
    run([
        PYTHON, "-c",
        "from PIL import Image; import sys; "
        "Image.open(sys.argv[1]).convert('RGBA').save(sys.argv[2], format='ICNS')",
        PROJECT / "ui" / "assets" / "pixel-cat.png", BUILD / "Aftertone.icns",
    ])
    run([
        PYTHON, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--distpath", BUILD / "dist", "--workpath", BUILD / "pyinstaller",
        PROJECT / "packaging" / "Aftertone.spec",
    ])

    application = BUILD / "dist" / "Aftertone.app"
    run(["codesign", "--verify", "--deep", "--strict", application])
    print("\nBuilt:", application)
    print("Copy this entire .app bundle to the Desktop or Applications folder.")


if __name__ == "__main__":
    main()
