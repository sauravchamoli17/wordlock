"""Wordlock."""
import ctypes
import os
import sys
from pathlib import Path

# On a bare Linux machine the drawing engine and MediaPipe ask for graphics-driver libraries that are not there. Wordlock
# draws on the processor and never calls them, so setup leaves empty stand-ins here, used only when the real ones are missing.
STANDINS = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "wordlock" / "lib"
DRIVERS = ("libGL.so.1", "libEGL.so.1", "libGLESv2.so.2", "libOpenGL.so.0")

if sys.platform.startswith("linux"):
    for name in DRIVERS:
        try:
            ctypes.CDLL(name)
        except OSError:
            if (STANDINS / name).exists():
                ctypes.CDLL(str(STANDINS / name), mode=ctypes.RTLD_GLOBAL)
