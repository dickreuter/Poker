"""Read a visible GGPoker table without sending screenshots over the network."""

import base64
from configparser import ConfigParser
from dataclasses import dataclass
import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import requests

from poker.app.engine import RANKS, SUITS
from poker.scraper.table_scraper import TableScraper
from poker.tools.screen_operations import get_ocr_float, ocr


class TableNotReady(ValueError):
    """The visible table cannot be read safely yet."""


@dataclass(frozen=True)
class TableState:  # pylint: disable=too-many-instance-attributes
    hole_cards: tuple[str, ...]
    board: tuple[str, ...] | None
    players: int | None
    pot: float | None
    call: float | None
    stack: float | None
    my_turn: bool | None
    warnings: tuple[str, ...] = ()


def load_profile(table_name="Official GG Poker"):
    """Fetch the existing GGPoker layout and templates, never the screen image."""
    config = ConfigParser()
    config.read(Path(__file__).resolve().parents[1] / "config.ini")
    base_url = config.get("main", "db").rstrip("/")
    response = requests.post(
        base_url + "/get_table",
        params={"table_name": table_name},
        timeout=15,
    )
    response.raise_for_status()
    profile = response.json()
    if not isinstance(profile, dict):
        raise ValueError("The GGPoker layout service returned invalid data")
    return {
        key: base64.b64decode(value, validate=True)
        if isinstance(value, str) and value.startswith("iV") else value
        for key, value in profile.items()
    }


def _image(data):
    with Image.open(io.BytesIO(data)) as image:
        return cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)


def _crop(image, area):
    return image[area["y1"]:area["y2"], area["x1"]:area["x2"]]


def _best_match(image, templates, max_error=0.12, min_margin=0.009):
    scores = []
    for card, template in templates.items():
        if image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
            continue
        result = cv2.matchTemplate(image, template, cv2.TM_SQDIFF_NORMED)
        scores.append((cv2.minMaxLoc(result)[0], card))
    scores.sort()
    if not scores or scores[0][0] > max_error:
        raise TableNotReady("A hole card could not be recognized")
    if len(scores) > 1 and scores[1][0] - scores[0][0] < min_margin:
        raise TableNotReady("A hole card is unclear; keep the table visible")
    return scores[0][1]


class GGPokerReader:  # pylint: disable=too-few-public-methods
    def __init__(self, profile):
        self.profile = profile
        self.corner = _image(profile["topleft_corner"])
        self.cards = {
            rank + suit: _image(profile[(rank + suit).lower()])
            for rank in RANKS for suit in SUITS
        }

    def _table(self, screenshot):
        image = cv2.cvtColor(np.array(screenshot.convert("RGB")), cv2.COLOR_RGB2BGR)
        if image.shape[0] < self.corner.shape[0] or image.shape[1] < self.corner.shape[1]:
            raise TableNotReady("The selected window is too small")
        result = cv2.matchTemplate(image, self.corner, cv2.TM_SQDIFF_NORMED)
        error, _, (x, y), _ = cv2.minMaxLoc(result)
        if error > 0.01:
            raise TableNotReady("GGPoker table not found; make sure it is visible")
        return screenshot.crop((x, y, x + 1500, y + 1100))

    def _board(self, image):
        area = _crop(image, self.profile["table_cards_area"])
        candidates = []
        for card, template in self.cards.items():
            if area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
                continue
            result = cv2.matchTemplate(area, template, cv2.TM_SQDIFF_NORMED)
            error, _, (x, y), _ = cv2.minMaxLoc(result)
            if error <= 0.08:
                candidates.append((error, x, y, template.shape[1], card))

        chosen = []
        for candidate in sorted(candidates):
            _, x, _, width, _ = candidate
            overlap = next(
                (other for other in chosen if abs(x - other[1]) < min(width, other[3])),
                None,
            )
            if overlap is None:
                chosen.append(candidate)
            elif candidate[4] != overlap[4] and candidate[0] - overlap[0] < 0.009:
                raise TableNotReady("A community card is unclear")
        self._check_board_outlines(area, chosen)
        board = tuple(item[4] for item in sorted(chosen, key=lambda item: item[1]))
        if len(board) not in (0, 3, 4, 5):
            raise TableNotReady("Community cards are still being dealt or are unclear")
        return board

    @staticmethod
    def _check_board_outlines(area, chosen):
        gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
        _, bright = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, _, width, height = cv2.boundingRect(contour)
            if width >= 12 and height >= 20 and cv2.contourArea(contour) >= 160:
                if not any(x <= item[1] < x + width for item in chosen):
                    raise TableNotReady("A community card could not be recognized")

    def read(self, screenshot):
        table_image = self._table(screenshot)
        image = cv2.cvtColor(np.array(table_image.convert("RGB")), cv2.COLOR_RGB2BGR)
        hole = tuple(
            _best_match(_crop(image, self.profile[key]), self.cards)
            for key in ("left_card_area", "right_card_area")
        )
        board = self._board(image)
        if len(set(hole + board)) != len(hole + board):
            raise TableNotReady("Cards were recognized more than once")

        scraper = TableScraper(self.profile)
        scraper.screenshot = table_image
        scraper.get_players_in_game()
        my_turn = scraper.is_my_turn()

        def number(area, player=None):
            value = ocr(table_image, area, self.profile, player)
            return None if value < 0 else value

        return TableState(
            hole_cards=hole,
            board=board,
            players=len(scraper.players_in_game),
            pot=number("total_pot_area"),
            call=number("call_value") if my_turn else None,
            stack=number("player_funds_area", "0"),
            my_turn=my_turn,
        )


class ClubGGReader(GGPokerReader):  # pylint: disable=too-few-public-methods
    """Read the four-color ClubGG layout at different window sizes."""

    def __init__(self, profile):
        super().__init__(profile)
        self.dimmed_cards = {
            card: (template.astype(np.float32) * 0.4).astype(np.uint8)
            for card, template in self.cards.items()
        }
        self._match_cache = {}

    def _cached_matches(self, name, area, max_error, include_dimmed=False):
        cached = self._match_cache.get(name)
        if cached is not None and np.array_equal(area, cached[0]):
            if cached[2] is not None:
                raise TableNotReady(cached[2])
            return cached[1]
        try:
            result = self._matches(area, max_error, include_dimmed)
        except TableNotReady as exc:
            self._match_cache[name] = (area.copy(), None, str(exc))
            raise
        self._match_cache[name] = (area.copy(), result, None)
        return result

    def _match_candidates(self, area, max_error, include_dimmed):
        candidates = []
        for card, template in self.cards.items():
            if area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
                continue
            variants = [template]
            if include_dimmed:
                variants.append(self.dimmed_cards[card])
            for variant in variants:
                result = cv2.matchTemplate(area, variant, cv2.TM_SQDIFF_NORMED)
                error, _, (x, y), _ = cv2.minMaxLoc(result)
                if error <= max_error + 0.02:
                    candidates.append((error, x, y, template.shape[1], card))
        return candidates

    def _matches(self, area, max_error, include_dimmed=False):
        candidates = self._match_candidates(area, max_error, include_dimmed)
        chosen = []
        for candidate in sorted(candidates):
            overlap = next(
                (other for other in chosen
                 if abs(candidate[1] - other[1]) < min(candidate[3], other[3]) / 2),
                None,
            )
            if overlap is None and candidate[0] <= max_error:
                chosen.append(candidate)
            elif overlap is not None and candidate[4] != overlap[4]:
                margin = 0.02 if overlap[0] > 0.12 else 0.008
                if candidate[0] - overlap[0] < margin:
                    raise TableNotReady("A ClubGG card is unclear")
        if include_dimmed:
            self._validate_board(area, chosen)
        return tuple(candidate[4] for candidate in sorted(chosen, key=lambda item: item[1]))

    @staticmethod
    def _validate_board(area, chosen):
        ordered = sorted(chosen, key=lambda item: item[1])
        # ClubGG deals left to right in five fixed slots after normalizing to 832px.
        slots = [round((item[1] - 26) / 64) for item in ordered]
        if (slots != list(range(len(slots)))
                or any(abs(item[1] - (26 + slot * 64)) > 14
                       for item, slot in zip(ordered, slots))):
            raise TableNotReady("A community card could not be recognized")
        gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 25, 75)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            if 45 <= width <= 80 and 60 <= height <= 110 and cv2.contourArea(contour) > 1800:
                if not any(x <= item[1] < x + width and y <= item[2] < y + height
                           for item in chosen):
                    raise TableNotReady("A community card could not be recognized")

    def read(self, screenshot):
        image = cv2.cvtColor(np.array(screenshot.convert("RGB")), cv2.COLOR_RGB2BGR)
        if image.shape[1] < 500 or image.shape[0] < 350:
            raise TableNotReady("The ClubGG table window is too small")
        header = image[:min(100, image.shape[0]), :]
        error, _, _, _ = cv2.minMaxLoc(
            cv2.matchTemplate(header, self.corner, cv2.TM_SQDIFF_NORMED)
        )
        if error > 0.01:
            raise TableNotReady("ClubGG table not found; make sure it is visible")
        height = round(image.shape[0] * 832 / image.shape[1])
        image = cv2.resize(image, (832, height), interpolation=cv2.INTER_AREA)
        hole_area = image[int(0.66 * height):int(0.91 * height), int(0.36 * 832):int(0.64 * 832)]
        board_area = image[int(0.36 * height):int(0.59 * height), int(0.28 * 832):int(0.72 * 832)]
        warnings = []
        try:
            hole = self._cached_matches("hole", hole_area, 0.18)
            if len(hole) != 2:
                raise TableNotReady("Waiting for two clear hole cards")
        except TableNotReady as exc:
            hole = ()
            warnings.append(str(exc))
        try:
            board = self._cached_matches("board", board_area, 0.08, include_dimmed=True)
            if len(board) not in (0, 3, 4, 5):
                raise TableNotReady("Community cards are still being dealt or are unclear")
        except TableNotReady as exc:
            board = None
            warnings.append(str(exc))
        if board is not None and len(set(hole + board)) != len(hole + board):
            hole = ()
            board = None
            warnings.append("Cards were recognized more than once")

        def number(box):
            x1, y1, x2, y2 = box
            crop = screenshot.crop((
                int(x1 * screenshot.width), int(y1 * screenshot.height),
                int(x2 * screenshot.width), int(y2 * screenshot.height),
            ))
            value = get_ocr_float(crop)
            return None if value < 0 else value

        return TableState(
            hole_cards=hole,
            board=board,
            players=None,
            pot=number((0.505, 0.352, 0.56, 0.395)),
            call=None,
            stack=number((0.46, 0.89, 0.54, 0.945)),
            my_turn=None,
            warnings=tuple(warnings),
        )
