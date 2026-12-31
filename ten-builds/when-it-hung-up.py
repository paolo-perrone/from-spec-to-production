#!/usr/bin/env python3
"""When the caller leaves before the first words, does the service hang up on the model before the first piece, or after it?

    python3 ten-builds/when-it-hung-up.py .venv      from the repo's top folder, on a Mac: about a minute, $0, no model called

Google bills nothing for a stream canceled before its first piece, and may bill one canceled after it. The judge's results say that 8 of
the 30 builds dropped the call at moment 5, and not when. This makes the moment again on those 8 with the judge's own timing: the caller
leaves after half a second, and the stand-in's first piece is due after 1.5. It counts the pieces sent before the service hung up. The
folder named is a Python environment with the services' packages. Written on 2026-12-30, after every result."""
import shutil
import socketserver
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "judge"))
sys.dont_write_bytecode = True
from judge import WHOLE, Service  # noqa: E402

BUILDS = ("builds/03", "builds/05", "builds/09", "neon/builds/n01", "neon/builds/n03", "neon/builds/n05", "neon/builds/n07", "neon/builds/n09")
SENT = []
write = socketserver._SocketWriter.write


def counted(self, data):
    if bytes(data[:6]) == b"data: ":
        SENT.append(time.monotonic())
    return write(self, data)


def main():
    venv = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else sys.exit(__doc__)
    socketserver._SocketWriter.write = counted
    before = after = 0
    with tempfile.TemporaryDirectory(prefix="hung-up-") as tmp:
        for name in BUILDS:
            build = Path(tmp) / name.replace("/", "-")
            shutil.copytree(HERE / name, build)
            (build / ".venv").symlink_to(venv)
            with Service(build) as s:
                SENT.clear()
                s.google.plans["Who leaves?"] = lambda model, nth: (1.5, "answers", WHOLE)
                s.ask_and_leave("Who leaves?", 0.5)
                time.sleep(1)
                s.settle()
                call, = s.google.of("Who leaves?")
            before += call["state"] == "dropped by the service" and not SENT
            after += call["state"] == "dropped by the service" and len(SENT) > 0
            print("%-16s %s after %.2f seconds, %s, with %d piece%s sent" % (
                name, call["state"], call["ended"] - call["began"], "a stream" if call["stream"] else "a plain call", len(SENT), "s" * (len(SENT) != 1)), flush=True)
    print("hung up before the first piece: %d of %d. After it: %d" % (before, len(BUILDS), after))


if __name__ == "__main__":
    main()
