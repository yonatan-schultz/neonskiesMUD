"""
Neon Skies dice engine.

Core mechanic: Sling [x] — roll x d6, succeed if any shows a 6.
Nothing modifies the target number; only the dice pool size changes.
"""

import random
from typing import Literal


def d6() -> int:
    return random.randint(1, 6)

def d3() -> int:
    r = d6()
    if r <= 2: return 1
    if r <= 4: return 2
    return 3

def d2() -> int:
    return 1 if d6() <= 3 else 2

def d6_add(n: int) -> int:
    """Roll one d6 and add n (for hazard table: D6 + level)."""
    return d6() + n


def sling(num_dice: int) -> tuple[bool, list[int]]:
    """
    Roll num_dice d6.  Succeed if any die shows a 6.
    Returns (success, [rolls]).
    Auto-success at 10+, auto-fail at 0-.
    """
    if num_dice >= 10:
        return True, [6]
    if num_dice <= 0:
        return False, []
    rolls = [d6() for _ in range(num_dice)]
    return (6 in rolls), rolls


def contest(
    a_dice: int,
    b_dice: int,
    label_a: str = "A",
    label_b: str = "B",
) -> tuple[Literal["a", "b"], list[int], list[int]]:
    """
    Both sides Sling simultaneously.
    Winner: the side that succeeded while the other failed.
    Tie: each loses one die and re-Slings until a winner or one side hits 0 (they lose).
    Returns ('a' or 'b', a_rolls, b_rolls).
    """
    a = a_dice
    b = b_dice

    all_a_rolls: list[int] = []
    all_b_rolls: list[int] = []

    while True:
        if a <= 0 and b <= 0:
            return random.choice(("a", "b")), all_a_rolls, all_b_rolls
        if a <= 0:
            return "b", all_a_rolls, all_b_rolls
        if b <= 0:
            return "a", all_a_rolls, all_b_rolls

        a_ok, a_rolls = sling(a)
        b_ok, b_rolls = sling(b)
        all_a_rolls.extend(a_rolls)
        all_b_rolls.extend(b_rolls)

        if a_ok and not b_ok:
            return "a", all_a_rolls, all_b_rolls
        if b_ok and not a_ok:
            return "b", all_a_rolls, all_b_rolls

        # Tie: both remove one die
        a -= 1
        b -= 1


def hazard_roll(omni_level: int) -> int:
    """D6 + current OmniNet level (for hazard table lookup)."""
    return d6_add(omni_level)
