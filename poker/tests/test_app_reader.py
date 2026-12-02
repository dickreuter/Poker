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

    def club_screenshot(self, hole=("KH", "8D"), board=("6C", "QS", "5S")):
        screen = np.full((600, 832, 3), 35, dtype=np.uint8)
        screen[:8, :8] = self.corner
        for card, x in zip(hole, (350, 405)):
            screen[450:466, x:x + 10] = self.images[card]
        for index, card in enumerate(board):
            x = 258 + index * 64
            image = self.images[card]
            if card == "5S":
                image = (image.astype(np.float32) * 0.4).astype(np.uint8)
            screen[225:241, x:x + 10] = image
        return Image.fromarray(screen)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_reads_scaled_cards_and_leaves_unknown_fields_empty(self, _ocr):
        state = ClubGGReader(self.profile).read(self.club_screenshot())

        self.assertEqual(state.hole_cards, ("KH", "8D"))
        self.assertEqual(state.board, ("6C", "QS", "5S"))
        self.assertEqual((state.pot, state.stack), (0.50, 9.70))
        self.assertIsNone(state.players)
        self.assertIsNone(state.call)
        self.assertIsNone(state.my_turn)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_displays_board_and_pot_without_visible_hole_cards(self, _ocr):
        state = ClubGGReader(self.profile).read(self.club_screenshot(hole=()))

        self.assertEqual(state.hole_cards, ())
        self.assertEqual(state.board, ("6C", "QS", "5S"))
        self.assertEqual((state.pot, state.stack), (0.50, 9.70))
        self.assertIn("Waiting for two clear hole cards", state.warnings)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_marks_incomplete_board_unknown_without_hiding_hole_cards(self, _ocr):
        state = ClubGGReader(self.profile).read(self.club_screenshot(board=("6C",)))

        self.assertEqual(state.hole_cards, ("KH", "8D"))
        self.assertIsNone(state.board)
        self.assertTrue(state.warnings)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_does_not_treat_missing_middle_card_as_turn(self, _ocr):
        screen = np.array(self.club_screenshot(board=("6C", "QS", "5S", "AH", "KD")))
        screen[225:241, 386:396] = 35

        state = ClubGGReader(self.profile).read(Image.fromarray(screen))

        self.assertIsNone(state.board)
        self.assertIn("A community card could not be recognized", state.warnings)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70])
    def test_clubgg_rejects_an_unrecognized_visible_trailing_card(self, _ocr):
        screen = np.array(self.club_screenshot(board=("6C", "QS", "5S")))
        screen[220:310, 450:510] = 255

        state = ClubGGReader(self.profile).read(Image.fromarray(screen))

        self.assertIsNone(state.board)
        self.assertIn("A community card could not be recognized", state.warnings)

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70, 0.60, 9.60])
    def test_clubgg_reuses_unchanged_card_regions_but_refreshes_numbers(self, _ocr):
        reader = ClubGGReader(self.profile)
        screenshot = self.club_screenshot()
        with patch.object(reader, "_matches", wraps=reader._matches) as matches:  # pylint: disable=protected-access
            first = reader.read(screenshot)
            second = reader.read(screenshot)

        self.assertEqual(matches.call_count, 2)
        self.assertEqual(first.board, second.board)
        self.assertEqual((second.pot, second.stack), (0.60, 9.60))

    @patch("poker.app.reader.get_ocr_float", side_effect=[0.50, 9.70, 0.60, 9.60])
    def test_clubgg_reuses_an_unchanged_unclear_board_result(self, _ocr):
        reader = ClubGGReader(self.profile)
        screenshot = self.club_screenshot()
        original_match = reader._matches  # pylint: disable=protected-access

        def match(area, max_error, include_dimmed):
            if include_dimmed:
                raise TableNotReady("A community card is unclear")
            return original_match(area, max_error, include_dimmed)

        with patch.object(reader, "_matches", side_effect=match) as matches:
            first = reader.read(screenshot)
            second = reader.read(screenshot)

        self.assertEqual(matches.call_count, 2)
        self.assertIsNone(first.board)
        self.assertEqual(first.warnings, second.warnings)
        self.assertEqual(second.pot, 0.60)


if __name__ == "__main__":
    unittest.main()
