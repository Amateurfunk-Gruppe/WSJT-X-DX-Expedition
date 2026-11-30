from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QRadioButton


class DoubleClickableRadioButton(QRadioButton):
    """Wie in WSJT-X: zusätzlich ein Signal für Doppelklick (z. B. Tx4: RRR <-> RR73)."""
    doubleClicked = pyqtSignal()

    def mouseDoubleClickEvent(self, e):
        self.doubleClicked.emit()
        super().mouseDoubleClickEvent(e)
