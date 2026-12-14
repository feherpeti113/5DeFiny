"""Default application entry point for the active machine simulator."""

import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent
VERSION = (PROJECT_ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE_SOURCE = PROJECT_ROOT / 'versions' / f'v{VERSION}' / 'source'
sys.path.insert(0, str(ACTIVE_SOURCE))

from PySide6.QtWidgets import QApplication

from core.ui import model_jobs
from core.ui.freeze_watch import FreezeWatch
from core.ui.main_window import MainWindow
from core.runtime_log import RuntimeLog


def run():
    """Start the active CoreXY/TriPointBed simulator."""
    runtime_log = RuntimeLog(PROJECT_ROOT / 'logs')
    runtime_log.capture_errors()
    try:
        app = QApplication(sys.argv)
        # GUI-01.2: stored machine / slicing profiles in the project data root
        window = MainWindow(runtime_log=runtime_log,
                            profile_root=PROJECT_ROOT / 'profiles')
        window.show()
        runtime_log.event('application_ready', version=VERSION)
        watch = FreezeWatch(runtime_log)
        watch.start()
        code = app.exec()
        watch.stop()
        if not model_jobs.shutdown():       # an abandoned STL load: it only reads
            runtime_log.event('application_forced_exit', code=code)
            runtime_log.finish()
            os._exit(code)
        return code
    except Exception as exc:
        runtime_log.error(exc)
        raise
    finally:
        runtime_log.finish()


if __name__ == '__main__':
    sys.exit(run())
