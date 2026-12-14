"""Entry point for the v2.0.11 machine simulator."""
import sys

from PySide6.QtWidgets import QApplication

from core.ui.main_window import MainWindow


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
