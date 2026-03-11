"""Sync resolution — Spike, Reboot, Interface."""

from __future__ import annotations
from typing import TYPE_CHECKING
from dice import contest, sling
from ansi import dice_result, success as asuccess, error as aerror, info

if TYPE_CHECKING:
    from combat import Combatant

# Device environment -> Cyber score
DEVICE_CYBER = {
    "appliance": 1,
    "residential": 2,
    "public": 3,
    "corporate": 4,
    "government": 5,
}


async def do_sync(
    attacker: "Combatant",
    defender: "Combatant",
    sync_type: str,
) -> list[str]:
    log = []
    sync_type = sync_type.lower()

    if attacker.is_player and attacker.session:
        char = attacker.session.character
        if char.no_neuralnet:
            return ["  Nulls cannot perform syncs — no neuralnet."]
        hacker_cyber = char.effective_cyber
        ace_rank = char.talent_rank("ACE HACK")
        mindlance = "mindlance" in char.cyphers
        biosflash = "biosflash" in char.cyphers
        bitflip = "bitflip" in char.cyphers
        from grafts import spike_bonus, reboot_bonus, interface_bonus, fault_amp_burn
        graft_spike  = spike_bonus(char)
        graft_reboot = reboot_bonus(char)
        graft_iface  = interface_bonus(char)
        graft_burn   = fault_amp_burn(char)
    else:
        hacker_cyber = attacker.cyber()
        ace_rank = 0
        mindlance = False
        biosflash = False
        bitflip = False
        char = None
        graft_spike = graft_reboot = graft_iface = graft_burn = 0

    if sync_type == "spike":
        if mindlance and char:
            char.consume_cypher("mindlance")
        return _do_spike(attacker, defender, hacker_cyber, ace_rank, mindlance,
                         extra_dice=graft_spike, extra_burn=graft_burn)
    elif sync_type == "reboot":
        if biosflash and char:
            char.consume_cypher("biosflash")
        return _do_reboot(attacker, defender, hacker_cyber, ace_rank, biosflash,
                          extra_dice=graft_reboot, extra_burn=graft_burn)
    elif sync_type == "interface":
        if bitflip and char:
            char.consume_cypher("bitflip")
        return _do_interface(attacker, defender, hacker_cyber, ace_rank, bitflip,
                             extra_dice=graft_iface)
    else:
        return [f"  Unknown sync type '{sync_type}'. Use: spike | reboot | interface"]


def _do_spike(attacker: "Combatant", defender: "Combatant", hacker_cyber: int, ace_rank: int, mindlance: bool = False, extra_dice: int = 0, extra_burn: int = 0) -> list[str]:
    log = [f"\n  {attacker.display_name()} SPIKE sync on {defender.display_name()}!"]
    target_cyber = defender.cyber()
    a_dice = hacker_cyber + ace_rank + (3 if mindlance else 0) + extra_dice
    if mindlance:
        log.append(info("  mindLance activated — +3D on Spike."))
    if extra_dice:
        log.append(info(f"  neuraldeck_warrior: +{extra_dice}D on Spike."))
    winner, a_r, b_r = contest(a_dice, target_cyber)
    log.append(f"  Contest [Cyber]: {dice_result(a_r)} vs {dice_result(b_r)}")
    if winner == "a":
        defender.take_wound(1)
        if extra_burn:
            if defender.is_player and defender.session:
                defender.session.character.take_burn(extra_burn)
            elif hasattr(defender, 'npc') and defender.npc:
                defender.npc.burn = getattr(defender.npc, 'burn', 0) + extra_burn
        log.append(f"  {asuccess('Spike hit!')} 1 direct damage + {extra_burn} extra burn to {defender.display_name()}." if extra_burn else
                   f"  {asuccess('Spike hit!')} 1 direct damage to {defender.display_name()}.")
    else:
        _apply_burn(attacker, 1, log)
    return log


def _do_reboot(attacker: "Combatant", defender: "Combatant", hacker_cyber: int, ace_rank: int, biosflash: bool = False, extra_dice: int = 0, extra_burn: int = 0) -> list[str]:
    log = [f"\n  {attacker.display_name()} REBOOT sync on {defender.display_name()}!"]
    target_cyber = defender.cyber()
    a_dice = hacker_cyber + ace_rank + (3 if biosflash else 0) + extra_dice
    if biosflash:
        log.append(info("  biosFlash activated — +3D on Reboot."))
    if extra_dice:
        log.append(info(f"  neuraldeck_saboteur: +{extra_dice}D on Reboot."))
    winner, a_r, b_r = contest(a_dice, target_cyber)
    log.append(f"  Contest [Cyber]: {dice_result(a_r)} vs {dice_result(b_r)}")
    if winner == "a":
        log.append(f"  {asuccess('Reboot!')} {defender.display_name()} is inoperable until their next turn.")
        # Mark combatant as rebooted (skip next action)
        defender.hindered = True  # repurposed: skip action signal
    else:
        _apply_burn(attacker, 1, log)
    return log


def _do_interface(attacker: "Combatant", defender: "Combatant", hacker_cyber: int, ace_rank: int, bitflip: bool = False, extra_dice: int = 0) -> list[str]:
    log = [f"\n  {attacker.display_name()} INTERFACE sync on device..."]
    target_cyber = defender.cyber() if not defender.is_player else 3
    a_dice = hacker_cyber + ace_rank + (3 if bitflip else 0) + extra_dice
    if bitflip:
        log.append(info("  bitFlip active — +3D on Interface."))
    if extra_dice:
        log.append(info(f"  neuraldeck_engineer: +{extra_dice}D on Interface."))
    winner, a_r, b_r = contest(a_dice, target_cyber)
    log.append(f"  Contest [Cyber]: {dice_result(a_r)} vs {dice_result(b_r)}")
    if winner == "a":
        log.append(f"  {asuccess('Interface established!')} Device is under your control.")
    else:
        _apply_burn(attacker, 1, log)
    return log


def _apply_burn(c: "Combatant", amount: int, log: list[str]) -> None:
    if c.is_player and c.session:
        taken = c.session.character.take_burn(amount)
        log.append(f"  {aerror('Sync failed')} — {taken} cyberburn. Total burn: {c.session.character.burn}/{c.session.character.cyber}")
    else:
        log.append(f"  {aerror('Sync failed.')} Feedback crackles back.")


# ---------------------------------------------------------------------------
# Freeform interface sync (non-combat)
# ---------------------------------------------------------------------------

async def interface_sync_freeform(
    char,
    device_name: str,
    device_env: str,
    hardened: bool = False,
) -> tuple[bool, list[str]]:
    """Attempt a freeform Interface sync against an environmental device."""
    log = []
    if char.no_neuralnet:
        return False, ["  Nulls cannot sync — no neuralnet."]

    target_cyber = DEVICE_CYBER.get(device_env.lower(), 3)
    hacker_cyber = char.effective_cyber
    ace_rank = char.talent_rank("ACE HACK")
    bitflip_bonus = 3 if "bitflip" in char.cyphers else 0
    if bitflip_bonus:
        char.consume_cypher("bitflip")
        log.append(info("  bitFlip activated — +3D on Interface."))
    a_dice = hacker_cyber + ace_rank + bitflip_bonus
    if hardened:
        a_dice = min(a_dice, 4)

    winner, a_r, b_r = contest(a_dice, target_cyber)
    log.append(f"  Interface sync on {device_name} (Cyber {target_cyber}{'  hardened' if hardened else ''}):")
    log.append(f"  {dice_result(a_r)} vs {dice_result(b_r)}")

    if winner == "a":
        log.append(f"  {asuccess('Interface established.')} Device responds.")
        return True, log
    else:
        char.take_burn(1)
        log.append(f"  {aerror('Sync failed.')} Feedback — 1 cyberburn (total {char.burn}/{char.cyber}).")
        return False, log
