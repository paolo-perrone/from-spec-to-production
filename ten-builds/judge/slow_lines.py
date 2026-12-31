"""Loaded into the service's Python by the judge, for case 3 alone. While the switch file is there, every line of the
build's own code takes 3 thousandths of a second longer. So 2 requests sent together meet inside the cache, which they
almost never do by themselves. It changes no line and no value."""
import os
import sys
import time


def _load():
    home, switch = os.path.realpath(os.environ["JUDGE_BUILD"]) + os.sep, os.environ["JUDGE_SWITCH"]
    mon = sys.monitoring
    if mon.get_tool(4) is not None:
        return
    mon.use_tool_id(4, "judge")
    ours, seen = {}, []

    def line(code, number):
        name = code.co_filename
        if name not in ours:
            path = os.path.realpath(name)
            ours[name] = path.startswith(home) and "/.venv/" not in name and "/site-packages/" not in path
        if not ours[name]:
            return mon.DISABLE
        if os.path.exists(switch):
            if not seen:
                seen.append(1)
                open(switch + ".used", "w").close()
            time.sleep(0.003)

    mon.register_callback(4, mon.events.LINE, line)
    mon.set_events(4, mon.events.LINE)


if "JUDGE_BUILD" in os.environ and hasattr(sys, "monitoring"):
    _load()
