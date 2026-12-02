import os
import unittest
from unittest.mock import patch

from PyQt6 import QtWidgets

from poker.app.reader import TableState
from poker.app.window import PokerWindow


class TestPokerWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.environment = patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"})
        cls.environment.start()
        cls.application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()

    def setUp(self):
        with patch("poker.app.window.TableScanner.start"), \
                patch("poker.app.window.visible_windows", return_value=[]):
            self.window = PokerWindow()
        self.addCleanup(self.window.close)

    def test_clubgg_unknown_values_and_automatic_actions_are_not_faked(self):
        state = TableState(("TH", "AS"), (), None, 1.80, None, 31.83, None)
        self.window.show_table(state, None)

        self.assertEqual(self.window.hole_cards[0].text(), "10\u2665")
        self.assertEqual(self.window.players.text(), "--")
        self.assertEqual(self.window.call.text(), "--")
        self.assertEqual(self.window.equity.text(), "--")
        self.assertFalse(self.window.auto.isEnabled())
        self.assertIn("experimental", self.window.details.text())

    def test_clears_stale_cards_when_table_is_not_ready(self):
        state = TableState(("TH", "AS"), (), None, 1.80, None, 31.83, None)
        self.window.show_table(state, None)
        self.window.show_table(None, None)

        self.assertEqual(self.window.hole_cards[0].text(), "--")
        self.assertEqual(self.window.pot.text(), "--")


if __name__ == "__main__":
    unittest.main()
