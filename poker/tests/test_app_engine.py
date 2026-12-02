import unittest

from poker.app.engine import estimate_equity, hand_rank


class TestHoldemEngine(unittest.TestCase):
    def test_quads_use_only_the_highest_kicker(self):
        board = ["2H", "2D", "2C", "2S", "AH"]
        self.assertEqual(hand_rank(board + ["3H", "4H"]),
                         hand_rank(board + ["KH", "QH"]))

    def test_six_high_straight_flush_beats_wheel(self):
        board = ["2H", "3H", "4H", "5H", "2C"]
        self.assertGreater(hand_rank(board + ["6H", "QD"]),
                           hand_rank(board + ["AH", "KD"]))

    def test_two_triplets_make_a_full_house(self):
        self.assertEqual(hand_rank(["AH", "AD", "AC", "KH", "KD", "KC", "2S"]),
                         (6, 14, 13))

    def test_board_royal_flush_splits_the_pot(self):
        equity = estimate_equity(["2C", "3D"], ["AH", "KH", "QH", "JH", "TH"],
                                 players=3, simulations=20, seed=3)
        self.assertAlmostEqual(equity, 1 / 3)

    def test_invalid_or_duplicate_cards_are_rejected(self):
        for hole, board in [
            (["AH", "AH"], []),
            (["AH", "ZZ"], []),
            (["AH", "KD"], ["2C"]),
        ]:
            with self.subTest(hole=hole, board=board):
                with self.assertRaises(ValueError):
                    estimate_equity(hole, board, players=2)

    def test_pocket_aces_against_one_random_opponent(self):
        equity = estimate_equity(["AH", "AD"], [], players=2, simulations=1000, seed=1)
        self.assertGreater(equity, 0.80)
        self.assertLess(equity, 0.90)


if __name__ == "__main__":
    unittest.main()
