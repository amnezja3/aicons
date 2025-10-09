from . import journald, dbus_systemd, metrics
from ..logging import setup
log = setup()

def run_observer():
    log.info("Observer (stub) started — journald/dbus/inotify wiring TBD.")
