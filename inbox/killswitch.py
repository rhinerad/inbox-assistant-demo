"""The kill switch. While it is on, the assistant takes no action of any kind and leaves all mail untouched.

  python -m inbox.killswitch on      stop everything (takes effect before the next action, within seconds)
  python -m inbox.killswitch off     resume
  python -m inbox.killswitch         show the current state
"""
import sys

from . import audit

if __name__ == "__main__":
    arg = (sys.argv[1:] or ["status"])[0].lower()
    if arg in ("on", "off"):
        audit.set_stopped(arg == "on", who="the command line")
    print("Kill switch is", "ON (assistant stopped)" if audit.stopped() else "off (assistant running)")
