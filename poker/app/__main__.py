"""Launch the rebuilt desktop assistant with ``python -m poker.app``."""

import logging
import sys

from PyQt6 import QtWidgets

from poker.app.window import PokerWindow


def main():
    logging.basicConfig(level=logging.INFO)
    application = QtWidgets.QApplication(sys.argv)
    window = PokerWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
