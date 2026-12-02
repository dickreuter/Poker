"""Simple, read-only GGPoker desktop interface."""

import logging
from pathlib import Path

from PIL import Image, ImageGrab
from PyQt6 import QtCore, QtWidgets
import psutil
import pywintypes
import win32gui
import win32process

from poker.app.engine import estimate_equity
from poker.app.reader import ClubGGReader, GGPokerReader, TableNotReady, load_profile

log = logging.getLogger(__name__)
EXAMPLE = Path(__file__).resolve().parents[1] / "tests" / "screenshots" / "ggpk6ocr.png"


def visible_windows():
    windows = []

    def collect(handle, _):
        if win32gui.IsWindowVisible(handle):
            title = win32gui.GetWindowText(handle).strip()
            if title and title != "Poker table assistant":
                windows.append((handle, title))

    win32gui.EnumWindows(collect, None)
    return windows


def is_clubgg_window(handle):
    try:
        _, process_id = win32process.GetWindowThreadProcessId(handle)
        return psutil.Process(process_id).name().lower() == "clubgg.exe"
    except (psutil.NoSuchProcess, pywintypes.error):
        return False
    except psutil.AccessDenied:
        log.warning("Could not inspect a window's process for ClubGG detection")
        return False


def gg_windows():
    names = ("ggpoker", "gg poker", "rush & cash")
    return [
        (handle, title) for handle, title in visible_windows()
        if (is_clubgg_window(handle) and title.lower() != "clubgg")
        or any(name in title.lower() for name in names)
    ]


class TableScanner(QtCore.QThread):
    status_changed = QtCore.pyqtSignal(str)
    table_changed = QtCore.pyqtSignal(object, object, object)

    def __init__(self):
        super().__init__()
        self.window_handle = None
        self.demo = False
        self.assumed_players = None

    def run(self):
        try:
            readers = {}
            self.status_changed.emit("Looking for a poker table...")
            cached_hand = None
            equity = None
            while not self.isInterruptionRequested():
                try:
                    demo = self.demo
                    selected_handle = self.window_handle
                    assumed_players = self.assumed_players
                    if demo:
                        with Image.open(EXAMPLE) as example:
                            image = example.copy()
                        source = "GGPoker"
                    else:
                        handle = selected_handle
                        if handle is None:
                            found = gg_windows()
                            if len(found) != 1:
                                raise TableNotReady(
                                    "Open a GGPoker table or select its window"
                                    if not found else "Select one GGPoker table above"
                                )
                            handle = found[0][0]
                        if not win32gui.IsWindow(handle) or win32gui.IsIconic(handle):
                            raise TableNotReady("The selected table is not visible")
                        try:
                            rect = win32gui.GetWindowRect(handle)
                        except pywintypes.error as exc:
                            raise TableNotReady("The selected table was closed") from exc
                        if rect[2] <= rect[0] or rect[3] <= rect[1]:
                            raise TableNotReady("The selected table has no visible area")
                        image = ImageGrab.grab(bbox=rect, all_screens=True)
                        source = "ClubGG" if is_clubgg_window(handle) else "GGPoker"
                    if source not in readers:
                        self.status_changed.emit(f"Loading the {source} table layout...")
                        readers[source] = (
                            ClubGGReader(load_profile("CLUBGGNEW"))
                            if source == "ClubGG" else GGPokerReader(load_profile())
                        )
                    reader = readers[source]
                    table = reader.read(image)
                    if (demo != self.demo or selected_handle != self.window_handle
                            or assumed_players != self.assumed_players):
                        continue
                    players = assumed_players if assumed_players is not None else table.players
                    hand = (table.hole_cards, table.board, players)
                    if (len(table.hole_cards) == 2 and table.board is not None
                            and players is not None and 2 <= players <= 6
                            and hand != cached_hand):
                        equity = estimate_equity(
                            table.hole_cards, table.board, players, simulations=1000
                        )
                        cached_hand = hand
                    elif (len(table.hole_cards) != 2 or table.board is None
                          or players is None or not 2 <= players <= 6):
                        equity = None
                        cached_hand = None
                    if (demo != self.demo or selected_handle != self.window_handle
                            or assumed_players != self.assumed_players):
                        continue
                    self.table_changed.emit(table, equity, assumed_players)
                    self.status_changed.emit("; ".join(table.warnings) if table.warnings else (
                        "Example screenshot" if demo else f"{source} connected (read only)"
                    ))
                except TableNotReady as exc:
                    cached_hand = None
                    equity = None
                    self.table_changed.emit(None, None, self.assumed_players)
                    self.status_changed.emit(str(exc))
                self.msleep(100)
        except Exception as exc:  # Keep failures visible rather than leaving a stale table on screen.
            log.exception("Table scanner stopped")
            self.table_changed.emit(None, None, self.assumed_players)
            self.status_changed.emit(f"Scanner stopped: {exc}")


class PokerWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Poker table assistant")
        self.resize(820, 720)
        self.setMinimumSize(720, 650)

        self.scanner = TableScanner()
        self.scanner.status_changed.connect(self.show_status)
        self.scanner.table_changed.connect(self.show_table)
        self._build_ui()
        self.refresh_windows()

    def _build_ui(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        layout = QtWidgets.QVBoxLayout(root)
        layout.setContentsMargins(30, 26, 30, 24)
        layout.setSpacing(18)

        heading = QtWidgets.QLabel("POKER  /  TABLE ASSIST")
        heading.setObjectName("eyebrow")
        layout.addWidget(heading)
        title = QtWidgets.QLabel("Your table, at a glance.")
        title.setObjectName("title")
        layout.addWidget(title)
        self.status = QtWidgets.QLabel("Starting...")
        self.status.setObjectName("status")
        layout.addWidget(self.status)

        row = QtWidgets.QHBoxLayout()
        self.source = QtWidgets.QComboBox()
        self.source.currentIndexChanged.connect(self.select_window)
        row.addWidget(self.source, 1)
        refresh = QtWidgets.QPushButton("Refresh windows")
        refresh.clicked.connect(self.refresh_windows)
        row.addWidget(refresh)
        self.demo = QtWidgets.QPushButton("Try example")
        self.demo.setCheckable(True)
        self.demo.toggled.connect(self.toggle_demo)
        row.addWidget(self.demo)
        layout.addLayout(row)

        player_row = QtWidgets.QHBoxLayout()
        player_label = QtWidgets.QLabel("EQUITY PLAYERS")
        player_label.setObjectName("eyebrow")
        player_row.addWidget(player_label)
        self.player_choice = QtWidgets.QComboBox()
        self.player_choice.addItem("Automatic / not set", None)
        for count in range(2, 7):
            self.player_choice.addItem(f"{count} players (assumed)", count)
        self.player_choice.currentIndexChanged.connect(self.select_players)
        player_row.addWidget(self.player_choice)
        player_row.addStretch()
        layout.addLayout(player_row)

        panel = QtWidgets.QFrame()
        panel.setObjectName("panel")
        table_layout = QtWidgets.QVBoxLayout(panel)
        table_layout.setContentsMargins(24, 22, 24, 24)
        table_layout.setSpacing(14)
        label = QtWidgets.QLabel("YOUR HAND")
        label.setObjectName("eyebrow")
        table_layout.addWidget(label)
        self.hole_cards = self._cards(table_layout, 2)
        label = QtWidgets.QLabel("COMMUNITY CARDS")
        label.setObjectName("eyebrow")
        table_layout.addWidget(label)
        self.board_cards = self._cards(table_layout, 5)
        layout.addWidget(panel)

        metrics = QtWidgets.QHBoxLayout()
        self.pot = self._metric(metrics, "POT")
        self.call = self._metric(metrics, "TO CALL")
        self.stack = self._metric(metrics, "STACK")
        self.players = self._metric(metrics, "PLAYERS")
        self.equity = self._metric(metrics, "RAW EQUITY")
        layout.addLayout(metrics)

        self.details = QtWidgets.QLabel(
            "Keep the table visible and unobstructed. Equity assumes random opponents."
        )
        self.details.setWordWrap(True)
        self.details.setObjectName("details")
        layout.addWidget(self.details)
        self.auto = QtWidgets.QPushButton("Automatic actions unavailable")
        self.auto.setEnabled(False)
        self.auto.setToolTip("Live table recognition and action safety must be verified first.")
        layout.addWidget(self.auto)
        layout.addStretch()
        self.setStyleSheet("""
            QWidget { background: #101820; color: #e8f0ed; font-family: Segoe UI; font-size: 13px; }
            QLabel#eyebrow { color: #8ca9a2; font-size: 11px; font-weight: 700; letter-spacing: 2px; }
            QLabel#title { font-size: 27px; font-weight: 700; }
            QLabel#status { color: #76ddba; font-size: 13px; }
            QLabel#details { color: #a7bbb6; }
            QFrame#panel { background: #172a29; border: 1px solid #264a40; border-radius: 14px; }
            QFrame#panel QLabel { background: transparent; }
            QFrame#panel QLabel#card { background: #f0f3ef; color: #182b26; border-radius: 8px;
                                       font-size: 22px; font-weight: 700; padding: 14px; min-width: 46px; }
            QLabel#metric { font-size: 23px; font-weight: 700; color: #e8f0ed; }
            QPushButton, QComboBox { background: #253630; border: 1px solid #3c5a50;
                                     border-radius: 7px; padding: 9px 12px; }
            QPushButton:checked { background: #2e745b; }
            QPushButton:disabled { color: #73827d; background: #1b2624; }
        """)

    @staticmethod
    def _cards(layout, count):
        row = QtWidgets.QHBoxLayout()
        cards = []
        for _ in range(count):
            card = QtWidgets.QLabel("--")
            card.setObjectName("card")
            card.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            row.addWidget(card)
            cards.append(card)
        row.addStretch()
        layout.addLayout(row)
        return cards

    @staticmethod
    def _metric(layout, title):
        column = QtWidgets.QVBoxLayout()
        label = QtWidgets.QLabel(title)
        label.setObjectName("eyebrow")
        value = QtWidgets.QLabel("--")
        value.setObjectName("metric")
        column.addWidget(label)
        column.addWidget(value)
        layout.addLayout(column)
        return value

    def refresh_windows(self):
        current = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem("Auto-detect GGPoker / ClubGG", None)
        for handle, title in visible_windows():
            self.source.addItem(title, handle)
        index = self.source.findData(current)
        self.source.setCurrentIndex(max(index, 0))
        self.source.blockSignals(False)
        self.select_window()
        if not self.scanner.isRunning():
            self.scanner.start()

    def select_window(self):
        self.scanner.window_handle = self.source.currentData()

    def toggle_demo(self, enabled):
        self.scanner.demo = enabled
        self.demo.setText("Stop example" if enabled else "Try example")

    def select_players(self):
        self.scanner.assumed_players = self.player_choice.currentData()
        self.equity.setText("--")

    def show_status(self, message):
        self.status.setText(message)
        color = "#76ddba" if "connected" in message else "#e5bd70"
        self.status.setStyleSheet(f"color: {color};")

    def show_table(self, table, equity, calculated_for=None):
        hole = table.hole_cards if table else ()
        board = table.board if table and table.board is not None else ()
        suits = {"C": "\u2663", "D": "\u2666", "H": "\u2665", "S": "\u2660"}
        for labels, cards in ((self.hole_cards, hole), (self.board_cards, board)):
            for index, label in enumerate(labels):
                if index < len(cards):
                    card = cards[index]
                    rank = "10" if card[0] == "T" else card[0]
                    label.setText(rank + suits[card[1]])
                    color = "#ad3d44" if card[1] in "DH" else "#182b26"
                    label.setStyleSheet(f"color: {color};")
                else:
                    label.setText("--")
                    label.setStyleSheet("")
        self.pot.setText(f"{table.pot:.2f}" if table and table.pot is not None else "--")
        self.call.setText(f"{table.call:.2f}" if table and table.call is not None else "--")
        self.stack.setText(f"{table.stack:.2f}" if table and table.stack is not None else "--")
        assumed_players = self.player_choice.currentData()
        if calculated_for != assumed_players:
            equity = None
        players = assumed_players if assumed_players is not None else (table.players if table else None)
        self.players.setText(str(players) if players is not None else "--")
        self.equity.setText(f"{equity:.0%}" if equity is not None else "--")
        if table and table.players is None:
            self.details.setText(
                "ClubGG recognition is experimental. Verify cards and amounts. "
                + (f"Equity assumes {assumed_players} players and random opponents."
                   if assumed_players is not None else
                   "Choose the player count to estimate equity; call amount is not yet supported.")
            )
        elif table and table.my_turn and table.pot is not None and table.call is not None:
            total = table.pot + table.call
            odds = table.call / total if total else 0
            self.details.setText(
                f"Your turn. Call break-even: {odds:.0%}. "
                "Equity assumes random opponents and is not a guaranteed outcome."
            )
        else:
            self.details.setText(
                "Keep the table visible and unobstructed. Equity assumes random opponents."
            )

    def closeEvent(self, event):
        self.scanner.requestInterruption()
        self.scanner.wait()
        super().closeEvent(event)
