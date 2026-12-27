"""Rio.exe's entry point (PyInstaller)."""
import os
import sys
from pathlib import Path

if sys.stdout is None:          # a windowed EXE has no console: keep library output in a log file
    home = Path(os.environ.get("RIO_HOME", Path.home() / ".rio"))
    home.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = open(home / "rio-desktop.log", "w", encoding="utf-8", errors="replace", buffering=1)

from desktop.main import main

if __name__ == "__main__":
    if "--check-voice" in sys.argv:          # after a build: does voice mode work inside the package? The answer is in the log
        from desktop import voice
        voice.warm_up()
        print("voice works,", len(voice.speak("Hello there.")), "bytes; heard nothing in silence:", voice.hear(bytes(32000)) == "")
        sys.exit()
    main()
