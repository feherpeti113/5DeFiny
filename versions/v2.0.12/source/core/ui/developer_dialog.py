"""GUI-01.2: the developer dialog (diagnostic and calibration tools).

Like the settings dialog it creates no functions of its own: the main window moves its
existing buttons here (GUI cube tests, the headless calibration / state / log replay runs,
the sphere calibration). They keep their signal connections, the same backend calls and the
same results; only their place changed. Not modal; hidden until asked for.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)


class DeveloperDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setObjectName('developer_dialog')
        self.setWindowTitle('Fejlesztői eszközök')
        self.setModal(False)
        self.groups = {}
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(8, 8, 8, 8)
        intro = QLabel('Diagnosztikai és kalibrációs eszközök. A szeleteléshez nem kellenek; '
                       'a futások, a beállítások és az eredmények ugyanazok, mint korábban.')
        intro.setObjectName('developer_intro')
        intro.setWordWrap(True)
        intro.setStyleSheet('color: #555;')
        self.body.addWidget(intro)
        self.body.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        close = QPushButton('Bezárás')
        close.setObjectName('developer_close')
        close.clicked.connect(self.close)
        self.close_button = close
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addLayout(row)
        self.resize(460, 560)

    def add_group(self, key, title, rows, note=None):
        """A titled group; ``rows`` are widgets or lists of widgets (one line each)."""
        group = QGroupBox(title)
        group.setObjectName(f'developer_{key}')
        box = QVBoxLayout(group)
        for row in rows:
            if isinstance(row, (list, tuple)):
                line = QHBoxLayout()
                for widget in row:
                    line.addWidget(widget)
                box.addLayout(line)
            else:
                box.addWidget(row)
        if note:
            label = QLabel(note)
            label.setWordWrap(True)
            label.setStyleSheet('color: #555;')
            box.addWidget(label)
        self.body.insertWidget(self.body.count() - 1, group)     # above the stretch
        self.groups[key] = group
        return group
