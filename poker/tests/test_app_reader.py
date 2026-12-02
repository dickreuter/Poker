import io
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from poker.app.engine import RANKS, SUITS
from poker.app.reader import ClubGGReader, GGPokerReader, TableNotReady


def png(array):
    output = io.BytesIO()
    Image.fromarray(array).save(output, format="PNG")
    return output.getvalue()


class TestGGPokerReader(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(42)
        self.images = {
            rank + suit: rng.integers(0, 256, (16, 10, 3), dtype=np.uint8)
            for rank in RANKS for suit in SUITS
        }
        self.corner = rng.integers(0, 256, (8, 8, 3), dtype=np.uint8)
        self.profile = {
            card.lower(): png(image) for card, image in self.images.items()
        }
        self.profile.update({
            "topleft_corner": png(self.corner),
            "left_card_area": {"x1": 10, "y1": 20, "x2": 20, "y2": 36},
            "right_card_area": {"x1": 30, "y1": 20, "x2": 40, "y2": 36},
            "table_cards_area": {"x1": 10, "y1": 55, "x2": 150, "y2": 80},
        })
        self.reader = GGPokerReader(self.profile)

    def screenshot(self, hole=("7S", "2H"), board=()):
        screen = np.full((120, 200, 3), 35, dtype=np.uint8)
        screen[:8, :8] = self.corner
        screen[20:36, 10:20] = self.images[hole[0]]
        screen[20:36, 30:40] = self.images[hole[1]]
        for index, card in enumerate(board):
            x = 10 + 25 * index
            screen[55:71, x:x + 10] = self.images[card]
        return Image.fromarray(screen)

    @patch("poker.app.reader.ocr")
    @patch("poker.app.reader.TableScraper")
    def test_reads_cards_and_table_values(self, scraper_class, mocked_ocr):
        scraper = scraper_class.return_value
        scraper.players_in_game = [0, 1, 2]
        scraper.is_my_turn.return_value = True
        mocked_ocr.side_effect = [0.08, 0.05, 1.78]

        state = self.reader.read(self.screenshot(board=("AH", "KD", "QC")))

        self.assertEqual(state.hole_cards, ("7S", "2H"))
        self.assertEqual(state.board, ("AH", "KD", "QC"))
        self.assertEqual((state.players, state.pot, state.call, state.stack), (3, 0.08, 0.05, 1.78))
        self.assertTrue(state.my_turn)

    def test_incomplete_board_is_not_accepted(self):
        with self.assertRaises(TableNotReady):
            self.reader.read(self.screenshot(board=("AH",)))

    def test_unrecognized_board_card_is_not_treated_as_preflop(self):
        screen = np.array(self.screenshot())
        screen[55:80, 10:30] = 255
        with self.assertRaises(TableNotReady):
            self.reader.read(Image.fromarray(screen))

    def test_duplicate_cards_are_not_accepted(self):
        with self.assertRaises(TableNotReady):
            self.reader.read(self.screenshot(hole=("7S", "7S")))

    def test_ambiguous_hole_card_is_not_accepted(self):
        profile = dict(self.profile)
        profile["6s"] = profile["7s"]
        with self.assertRaises(TableNotReady):
            GGPokerReader(profile).read(self.screenshot())

    def test_missing_table_is_not_accepted(self):
        with self.assertRaises(TableNotReady):
            self.reader.read(Image.new("RGB", (200, 120), "black"))

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_reads_scaled_cards_and_leaves_unknown_fields_empty(self, _ocr):
        screen = np.full((600, 832, 3), 35, dtype=np.uint8)
        screen[:8, :8] = self.corner
        screen[450:466, 350:360] = self.images["KH"]
        screen[450:466, 405:415] = self.images["8D"]
        for index, card in enumerate(("6C", "QS", "5S")):
            x = 280 + index * 40
            image = self.images[card]
            if card == "5S":
                image = (image.astype(np.float32) * 0.4).astype(np.uint8)
            screen[225:241, x:x + 10] = image

        state = ClubGGReader(self.profile).read(Image.fromarray(screen))

        self.assertEqual(state.hole_cards, ("KH", "8D"))
        self.assertEqual(state.board, ("6C", "QS", "5S"))
        self.assertEqual((state.pot, state.stack), (0.50, 9.70))
        self.assertIsNone(state.players)
        self.assertIsNone(state.call)
        self.assertIsNone(state.my_turn)


if __name__ == "__main__":
    unittest.main()
