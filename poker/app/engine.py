"""Hold'em hand ranking and Monte Carlo equity."""

from collections import Counter
import random

RANKS = "23456789TJQKA"
SUITS = "CDHS"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)


def _straight_high(ranks):
    unique = set(ranks)
    if 14 in unique:
        unique.add(1)
    for high in range(14, 4, -1):
        if all(rank in unique for rank in range(high - 4, high + 1)):
            return high
    return 0


def hand_rank(cards):  # pylint: disable=too-many-return-statements,too-many-branches
    """Return a comparable score for a five- to seven-card hand."""
    if not 5 <= len(cards) <= 7 or len(set(cards)) != len(cards):
        raise ValueError("A hand must contain five to seven different cards")
    if any(card not in DECK for card in cards):
        raise ValueError("Invalid card")

    ranks = [RANKS.index(card[0]) + 2 for card in cards]
    counts = Counter(ranks)
    ordered = sorted(counts, reverse=True)

    for suit in SUITS:
        suited = [rank for card, rank in zip(cards, ranks) if card[1] == suit]
        if len(suited) >= 5:
            straight_flush = _straight_high(suited)
            if straight_flush:
                return (8, straight_flush)
            flush = tuple(sorted(suited, reverse=True)[:5])
            break
    else:
        flush = None

    quads = [rank for rank in ordered if counts[rank] == 4]
    if quads:
        return (7, quads[0], max(rank for rank in ordered if rank != quads[0]))
    trips = [rank for rank in ordered if counts[rank] >= 3]
    if trips:
        pairs = [rank for rank in ordered if rank != trips[0] and counts[rank] >= 2]
        if pairs:
            return (6, trips[0], pairs[0])
    if flush:
        return (5, *flush)
    straight = _straight_high(ordered)
    if straight:
        return (4, straight)
    if trips:
        return (3, trips[0], *[rank for rank in ordered if rank != trips[0]][:2])
    pairs = [rank for rank in ordered if counts[rank] >= 2]
    if len(pairs) >= 2:
        return (2, pairs[0], pairs[1], max(rank for rank in ordered if rank not in pairs[:2]))
    if pairs:
        return (1, pairs[0], *[rank for rank in ordered if rank != pairs[0]][:3])
    return (0, *ordered[:5])


def estimate_equity(hole_cards, board, players, simulations=500, seed=None):
    """Estimate pot share against random opponents, including split pots."""
    known = tuple(hole_cards) + tuple(board)
    if len(hole_cards) != 2 or len(board) not in (0, 3, 4, 5):
        raise ValueError("Two hole cards and zero, three, four, or five board cards are required")
    if len(set(known)) != len(known) or any(card not in DECK for card in known):
        raise ValueError("Cards must be valid and distinct")
    if not 2 <= players <= 6 or simulations <= 0:
        raise ValueError("Choose two to six players and a positive simulation count")

    remaining = [card for card in DECK if card not in known]
    missing_board = 5 - len(board)
    rng = random.Random(seed)
    total = 0.0
    for _ in range(simulations):
        draw = rng.sample(remaining, missing_board + 2 * (players - 1))
        community = tuple(board) + tuple(draw[:missing_board])
        opponents = draw[missing_board:]
        scores = [hand_rank(tuple(hole_cards) + community)]
        scores.extend(
            hand_rank(tuple(opponents[index:index + 2]) + community)
            for index in range(0, len(opponents), 2)
        )
        best = max(scores)
        if scores[0] == best:
            total += 1 / scores.count(best)
    return total / simulations
