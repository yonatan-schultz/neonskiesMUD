"""Psionic talent actions — Awakened characters only."""

from __future__ import annotations
from typing import TYPE_CHECKING
from dice import sling, d6
from ansi import success as asuccess, error as aerror, info, warning, dice_result

if TYPE_CHECKING:
    from character import Character
    from server import PlayerSession

PSIONIC_COMMANDS = (
    "empathy", "kineticism", "precognition",
    "sympatheticism", "telekinesis", "translocation",
)

_GUARD = "  You are not Awakened — psionic talents are unavailable."


def _check_awakened(char: "Character", talent: str) -> list[str] | None:
    """Return error log if not eligible, else None."""
    if not char.awakened:
        return [_GUARD]
    if char.talent_rank(talent) == 0:
        return [f"  You have no ranks in {talent.upper()}."]
    return None


# ---------------------------------------------------------------------------
# EMPATHY
# ---------------------------------------------------------------------------

def use_empathy(char: "Character") -> list[str]:
    """Sling[4+Soul] → know surface thoughts of Ranks people in Close Proximity."""
    err = _check_awakened(char, "EMPATHY")
    if err:
        return err
    rank = char.talent_rank("EMPATHY")
    pool = 4 + char.pillar_score("soul")
    ok, rolls = sling(pool)
    log = [info(f"  EMPATHY [{pool}D]: {dice_result(rolls)}")]
    if ok:
        log.append(asuccess(
            f"  Thoughts bleed into your mind. You perceive the surface intentions "
            f"of up to {rank} {'person' if rank == 1 else 'people'} nearby."
        ))
    else:
        log.append(aerror("  The mental reach dissipates. Nothing."))
    return log


# ---------------------------------------------------------------------------
# KINETICISM
# ---------------------------------------------------------------------------

def use_kineticism(char: "Character", target_name: str):
    """Sling[4+Mind] → deal Ranks direct damage to target.
    Returns (list[str], ok: bool, rank: int) on main path; list[str] on eligibility error."""
    err = _check_awakened(char, "KINETICISM")
    if err:
        return err
    rank = char.talent_rank("KINETICISM")
    pool = 4 + char.pillar_score("mind")
    ok, rolls = sling(pool)
    log = [info(f"  KINETICISM on {target_name} [{pool}D]: {dice_result(rolls)}")]
    if ok:
        log.append(asuccess(
            f"  Kinetic force erupts! {target_name} takes {rank} direct damage."
        ))
    else:
        log.append(aerror("  The kinetic focus collapses. No effect."))
    return log, ok, rank


# ---------------------------------------------------------------------------
# PRECOGNITION (downtime Sleep only)
# ---------------------------------------------------------------------------

def use_precognition(char: "Character") -> list[str]:
    """At downtime Sleep: Sling[4+Mind] → gain Ranks extra Deus Ex."""
    err = _check_awakened(char, "PRECOGNITION")
    if err:
        return err
    rank = char.talent_rank("PRECOGNITION")
    pool = 4 + char.pillar_score("mind")
    ok, rolls = sling(pool)
    log = [info(f"  PRECOGNITION (Sleep) [{pool}D]: {dice_result(rolls)}")]
    if ok:
        # Each Deus Ex beyond the normal one stacks
        char.deus_ex_bonus += rank
        log.append(asuccess(
            f"  Visions of tomorrow flood your rest. +{rank} Deus Ex for the coming day."
        ))
    else:
        log.append(info("  The visions are murky. No extra foresight tonight."))
    return log


# ---------------------------------------------------------------------------
# SYMPATHETICISM
# ---------------------------------------------------------------------------

def use_sympatheticism(char: "Character", target_char: "Character | None") -> list[str]:
    """Sling[4+Soul] → recover best of [Ranks]D6 wounds from chosen targets."""
    err = _check_awakened(char, "SYMPATHETICISM")
    if err:
        return err
    rank = char.talent_rank("SYMPATHETICISM")
    pool = 4 + char.pillar_score("soul")
    ok, rolls = sling(pool)
    heal_target = target_char if target_char else char
    log = [info(f"  SYMPATHETICISM on {heal_target.engram} [{pool}D]: {dice_result(rolls)}")]
    if ok:
        heal_rolls = [d6() for _ in range(rank)]
        healed = max(heal_rolls)
        actual = heal_target.heal_wound(healed)
        log.append(asuccess(
            f"  Empathic resonance closes {actual} wound(s) on {heal_target.engram}. "
            f"(Rolled {heal_rolls}, used {healed})"
        ))
    else:
        log.append(aerror("  The resonance breaks. No healing."))
    return log


# ---------------------------------------------------------------------------
# TELEKINESIS
# ---------------------------------------------------------------------------

_TK_LIMITS = {1: "500kg", 2: "5,000kg", 3: "50,000kg"}

def use_telekinesis(char: "Character", object_desc: str) -> list[str]:
    """Sling[4+Body] → move object ~30m; weight limit scales with rank."""
    err = _check_awakened(char, "TELEKINESIS")
    if err:
        return err
    rank = char.talent_rank("TELEKINESIS")
    pool = 4 + char.pillar_score("body")
    ok, rolls = sling(pool)
    limit = _TK_LIMITS.get(rank, "500kg")
    log = [info(f"  TELEKINESIS [{pool}D]: {dice_result(rolls)}")]
    if ok:
        log.append(asuccess(
            f"  You seize '{object_desc}' with your mind and move it ~30m. "
            f"(Rank {rank} — up to {limit})"
        ))
    else:
        log.append(aerror(f"  The mental grip fails. '{object_desc}' doesn't budge."))
    return log


# ---------------------------------------------------------------------------
# TRANSLOCATION
# ---------------------------------------------------------------------------

def use_translocation(char: "Character", targets: list[str]) -> list[str]:
    """Sling[4+Body] → teleport self + up to Ranks others within Close Proximity."""
    err = _check_awakened(char, "TRANSLOCATION")
    if err:
        return err
    rank = char.talent_rank("TRANSLOCATION")
    pool = 4 + char.pillar_score("body")
    ok, rolls = sling(pool)
    max_others = rank
    actual_targets = targets[:max_others]
    log = [info(f"  TRANSLOCATION [{pool}D]: {dice_result(rolls)}")]
    if ok:
        who = ", ".join([char.engram] + actual_targets) if actual_targets else char.engram
        log.append(asuccess(f"  Space folds. {who} blink to a chosen nearby point."))
    else:
        log.append(aerror("  The spatial fold collapses. Nobody moves."))
    return log
