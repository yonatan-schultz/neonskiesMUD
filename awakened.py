"""Awakened mechanic — psionic potential triggered by first entering subdued."""

from __future__ import annotations
from typing import TYPE_CHECKING
from dice import sling, d3
from ansi import success as asuccess, error as aerror, warning, info, dice_result

if TYPE_CHECKING:
    from character import Character


def attempt_awakening(char: "Character") -> list[str]:
    """
    Called when a character enters subdued for the first time (char.awakening_pending=True).
    Roll: Sling[1 + NATURAL SPARK ranks × 3]
    Success: gain 3D3+1 DevPoints, full recovery, set awakened=True
    Fail with a 1 in results: instant death (cybernecrosis)
    Fail without a 1: subdued, no awakening
    """
    if not char.awakening_pending:
        return []
    char.awakening_pending = False

    log = []
    log.append(warning("  ╔══════════════════════════════════════════════════╗"))
    log.append(warning("  ║  AWAKENING — neural signature destabilising...  ║"))
    log.append(warning("  ╚══════════════════════════════════════════════════╝"))

    spark_rank = char.talent_rank("NATURAL SPARK")
    pool = 1 + spark_rank * 3
    ok, rolls = sling(pool)
    log.append(info(f"  Sling[{pool}D]: {dice_result(rolls)}"))

    if ok:
        pts = d3() + d3() + d3() + 1
        char.dev_pts += pts
        char.awakened = True
        char.wounds = 0
        char.burn = 0
        char.system_shocks = []
        char.is_subdued = False
        log.append(asuccess(f"  AWAKENED! The power tears through you. Gain {pts} DevPoints."))
        log.append(asuccess("  Full recovery — all wounds, burn, and shocks cleared."))
        log.append(info("  Spend DevPoints on Psionic Talents: EMPATHY | KINETICISM |"))
        log.append(info("  PRECOGNITION | SYMPATHETICISM | TELEKINESIS | TRANSLOCATION"))
    else:
        if 1 in rolls:
            # Instant death — brain fried
            char.cybernecrosis = True
            char.is_subdued = True
            log.append(aerror("  A 1 in the roll. The surge fries your neural architecture."))
            log.append(aerror("  CYBERNECROSIS. Your mind ceases. YOU ARE DEAD."))
        else:
            log.append(aerror("  The awakening fails. The potential collapses. You remain subdued."))

    return log
