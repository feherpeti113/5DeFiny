"""Entry point for the v2.0.12 machine simulator."""
import os
import sys

from PySide6.QtWidgets import QApplication

from core.ui import model_jobs
from core.ui.main_window import DEFAULT_PROFILE_ROOT, MainWindow


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow(profile_root=DEFAULT_PROFILE_ROOT)    # GUI-01.2
    window.show()
    code = app.exec()
    if not model_jobs.shutdown():       # an abandoned STL load: it only reads
        os._exit(code)
    sys.exit(code)
