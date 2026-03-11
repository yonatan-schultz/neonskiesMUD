"""Tests for the Neon Skies dice engine — Phase 2."""
from unittest.mock import patch
import pytest
from dice import sling, contest, hazard_roll, d6_add


class TestSling:
    def test_zero_dice_always_fails(self):
        ok, rolls = sling(0)
        assert ok is False
        assert rolls == []

    def test_negative_dice_always_fails(self):
        ok, rolls = sling(-5)
        assert ok is False
        assert rolls == []

    def test_ten_or_more_dice_always_succeeds(self):
        for n in (10, 11, 20):
            ok, rolls = sling(n)
            assert ok is True, f"Expected auto-success at {n} dice"

    def test_returns_correct_number_of_rolls(self):
        for n in (1, 2, 3, 5):
            _, rolls = sling(n)
            assert len(rolls) == n

    def test_all_rolls_in_d6_range(self):
        _, rolls = sling(9)
        for r in rolls:
            assert 1 <= r <= 6

    def test_success_when_six_present(self):
        with patch("dice.d6", return_value=6):
            ok, rolls = sling(3)
        assert ok is True
        assert all(r == 6 for r in rolls)

    def test_failure_when_no_six(self):
        with patch("dice.d6", return_value=1):
            ok, rolls = sling(5)
        assert ok is False
        assert all(r == 1 for r in rolls)

    def test_single_die_six_succeeds(self):
        with patch("dice.d6", return_value=6):
            ok, _ = sling(1)
        assert ok is True

    def test_single_die_non_six_fails(self):
        with patch("dice.d6", return_value=3):
            ok, _ = sling(1)
        assert ok is False


class TestContest:
    def test_a_wins_when_only_a_succeeds(self):
        # a=10 auto-success, b=1 with fixed roll of 3 (fail)
        with patch("dice.d6", return_value=3):
            winner, _, _ = contest(10, 1)
        assert winner == "a"

    def test_b_wins_when_only_b_succeeds(self):
        with patch("dice.d6", return_value=3):
            winner, _, _ = contest(1, 10)
        assert winner == "b"

    def test_b_wins_when_a_runs_out(self):
        # Both get same result; eventually a hits 0 first
        # Force tie scenario: both succeed each round until a runs out
        # Use a=1, b=2 with both rolling 6 — ties reduce dice; a hits 0 first
        roll_seq = iter([6, 6,   # round 1: tie, both succeed — a=0, b=1 next round
                         6, 6])  # if needed
        with patch("dice.d6", side_effect=roll_seq):
            winner, _, _ = contest(1, 2)
        assert winner == "b"

    def test_returns_rolls_for_both_sides(self):
        winner, a_rolls, b_rolls = contest(5, 5)
        assert isinstance(a_rolls, list)
        assert isinstance(b_rolls, list)

    def test_winner_is_a_or_b(self):
        for _ in range(20):
            winner, _, _ = contest(3, 3)
            assert winner in ("a", "b")

    def test_a_zero_dice_b_wins(self):
        winner, _, _ = contest(0, 3)
        assert winner == "b"

    def test_b_zero_dice_a_wins(self):
        winner, _, _ = contest(3, 0)
        assert winner == "a"


class TestHazardRoll:
    def test_returns_int_in_expected_range(self):
        for level in range(6):
            roll = hazard_roll(level)
            assert level + 1 <= roll <= level + 6, f"Roll {roll} out of range for level {level}"

    def test_minimum_is_level_plus_one(self):
        with patch("dice.d6", return_value=1):
            for level in range(6):
                roll = hazard_roll(level)
                assert roll == level + 1

    def test_maximum_is_level_plus_six(self):
        with patch("dice.d6", return_value=6):
            for level in range(6):
                roll = hazard_roll(level)
                assert roll == level + 6
