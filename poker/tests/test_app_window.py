import os
import unittest
from unittest.mock import MagicMock, patch

from PyQt6 import QtWidgets

from poker.app.reader import TableState
from poker.app.window import PokerWindow, TableScanner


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

    def test_shows_board_when_hole_cards_are_unavailable(self):
        state = TableState((), ("AH", "KD", "QC"), None, 1.80, None, 31.83, None,
                           ("Waiting for two clear hole cards",))
        self.window.show_table(state, None)

        self.assertEqual(self.window.hole_cards[0].text(), "--")
        self.assertEqual(self.window.board_cards[0].text(), "A\u2665")
        self.assertEqual(self.window.pot.text(), "1.80")

    def test_explicit_player_count_is_labeled_as_an_assumption(self):
        state = TableState(("TH", "AS"), (), None, 1.80, None, 31.83, None)
        self.window.player_choice.setCurrentIndex(self.window.player_choice.findData(3))
        self.window.show_table(state, 0.42, 3)

        self.assertEqual(self.window.players.text(), "3")
        self.assertEqual(self.window.equity.text(), "42%")
        self.assertIn("assumes 3 players", self.window.details.text())

    def test_discards_equity_computed_for_previous_player_selection(self):
        state = TableState(("TH", "AS"), (), None, 1.80, None, 31.83, None)
        self.window.player_choice.setCurrentIndex(self.window.player_choice.findData(3))
        self.window.show_table(state, 0.42, 2)

        self.assertEqual(self.window.equity.text(), "--")

    def test_scanner_uses_explicit_player_count_for_equity(self):
        state = TableState(("TH", "AS"), (), None, 1.80, None, 31.83, None)
        scanner = TableScanner()
        scanner.demo = True
        scanner.assumed_players = 3
        reader = MagicMock()
        reader.read.return_value = state
        with patch.object(scanner, "isInterruptionRequested", side_effect=[False, True]), \
                patch.object(scanner, "msleep"), \
                patch("poker.app.window.load_profile"), \
                patch("poker.app.window.GGPokerReader", return_value=reader), \
                patch("poker.app.window.estimate_equity", return_value=0.42) as estimate:
            scanner.run()

        estimate.assert_called_once_with(("TH", "AS"), (), 3, simulations=1000)


if __name__ == "__main__":
    unittest.main()
