"""Combat system — structured turn-based mode."""

from __future__ import annotations
import asyncio, random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from dice import sling, contest, d3
from items import Item, DamageType

if TYPE_CHECKING:
    from character import Character
    from npc import NPC
    from server import PlayerSession

# Active combat sessions keyed by room_id
ACTIVE_COMBATS: dict[str, "CombatSession"] = {}


# ---------------------------------------------------------------------------
# Combatant wrapper
# ---------------------------------------------------------------------------

@dataclass
class Combatant:
    engram: str           # unique id (player engram or npc.id)
    is_player: bool
    maneuver: str = "skirmish"   # skirmish|hold|cover|protect|flee
    protect_target: str = ""
    hindered: bool = False       # -3D on next attack
    is_subdued: bool = False

    # Reference objects (not serialised)
    session: Optional["PlayerSession"] = field(default=None, repr=False)
    npc: Optional["NPC"] = field(default=None, repr=False)

    def display_name(self) -> str:
        if self.is_player and self.session:
            return self.session.character.engram
        if self.npc:
            return self.npc.name
        return self.engram

    def pillar(self, name: str) -> int:
        if self.is_player and self.session:
            return self.session.character.pillar_score(name)
        if self.npc:
            return getattr(self.npc, name.lower(), 2)
        return 2

    def cyber(self) -> int:
        if self.is_player and self.session:
            return self.session.character.effective_cyber
        if self.npc:
            return self.npc.cyber
        return 1

    def take_wound(self, n: int) -> tuple[int, bool]:
        """Returns (wounds_taken, is_now_subdued)."""
        if self.is_player and self.session:
            taken = self.session.character.take_wound(n)
            sub = self.session.character.is_subdued
            self.is_subdued = sub
            return taken, sub
        if self.npc:
            taken = self.npc.take_wound(n)
            self.is_subdued = self.npc.is_subdued
            return taken, self.npc.is_subdued
        return 0, False

    def armor_val(self) -> int:
        base = 0
        if self.is_player and self.session:
            aw = self.session.character.equipped_armor
            if aw:
                base = Item.from_dict(aw).armor_val
            from grafts import armor_bonus
            base += armor_bonus(self.session.character)
        return base

    def armor_types(self) -> list[DamageType]:
        if self.is_player and self.session:
            aw = self.session.character.equipped_armor
            if aw:
                return Item.from_dict(aw).armor_types
        return []

    def talent_rank(self, name: str) -> int:
        if self.is_player and self.session:
            return self.session.character.talent_rank(name)
        return 0

    def knack(self) -> int:
        if self.is_player and self.session:
            return self.session.character.knack
        if self.npc:
            return self.npc.knack
        return 0

    def spend_knack(self, n: int = 1) -> bool:
        if self.is_player and self.session:
            if self.session.character.knack >= n:
                self.session.character.knack -= n
                return True
            return False
        if self.npc:
            if self.npc.knack >= n:
                self.npc.knack -= n
                return True
        return False


# ---------------------------------------------------------------------------
# Attack resolution helper
# ---------------------------------------------------------------------------

def resolve_attack(
    attacker: Combatant,
    defender: Combatant,
    weapon: Optional[Item],
    extra_dice: int = 0,
) -> tuple[int, list[str]]:
    """
    Returns (wounds_inflicted, log_lines).
    """
    log: list[str] = []

    if weapon is None:
        # Unarmed
        dmg = 0
        ap_val = 1
        dmg_types: list[DamageType] = [DamageType.MELEE]
        hands = 1
        base_dice = hands
        talent_bonus = attacker.talent_rank("CLOSE COMBAT (Unarmed)") * 1
    elif weapon.damage_types and DamageType.MELEE in weapon.damage_types or DamageType.ENERGY in weapon.damage_types:
        # Melee weapon
        dmg = weapon.dmg
        ap_val = weapon.ap
        dmg_types = weapon.damage_types
        hands = weapon.hands
        base_dice = hands
        cc_rank = attacker.talent_rank("CLOSE COMBAT (Melee)")
        talent_bonus = cc_rank
    else:
        # Ranged — Sling [hands]
        dmg = weapon.dmg
        ap_val = weapon.ap
        dmg_types = weapon.damage_types
        hands = weapon.hands
        base_dice = hands
        imm_rank = attacker.talent_rank("FIREARMS (IMMOLATIVE)")
        if DamageType.FUSION in dmg_types:
            talent_bonus = imm_rank * 2
        else:
            talent_bonus = 0

    # Maneuver modifiers
    hold_bonus = 0
    cover_penalty = 0
    if attacker.maneuver == "hold":
        hold_bonus = 2
    if defender.maneuver == "cover":
        cover_penalty = -2

    # Graft bonuses for attacker
    graft_atk_bonus = 0
    if attacker.is_player and attacker.session:
        from grafts import first_attack_bonus, mad_module_attack_bonus
        char_a = attacker.session.character
        graft_atk_bonus += first_attack_bonus(char_a)
        graft_atk_bonus += mad_module_attack_bonus(char_a)

    # Extra dice (from talents, boosters, etc.)
    total_dice = base_dice + talent_bonus + extra_dice + hold_bonus + cover_penalty + graft_atk_bonus
    if attacker.hindered:
        total_dice -= 3
        attacker.hindered = False
        log.append("  (hindered: -3D)")

    # Defender Hold bonus if both holding
    if defender.maneuver == "hold" and weapon and DamageType.MELEE not in weapon.damage_types:
        if attacker.maneuver == "hold":
            hold_bonus_def = 2  # only one of the +2D bonuses applies
        else:
            hold_bonus_def = 2
        # This applies to the defender's side — handled via contest for melee
        # For ranged, defender hold = attacker gets +2D (already attacker hold bonus adds)
        # The rule: "anyone attacking you with a firearm applies a +2D bonus"
        # So if attacker is NOT holding, defender hold gives attacker +2D on fire attack
        if attacker.maneuver != "hold":
            total_dice += 2

    is_melee = weapon is None or (DamageType.MELEE in weapon.damage_types or DamageType.ENERGY in weapon.damage_types)

    from ansi import dice_result, success as asuccess, damage as adamage, info

    if is_melee:
        # Contest [Hands]
        def_dice = defender.pillar("body")  # base for melee defence
        if defender.maneuver == "hold":
            def_dice += 2
        winner, a_rolls, b_rolls = contest(total_dice, def_dice)
        log.append(f"  Melee contest: {attacker.display_name()} {dice_result(a_rolls)} vs {defender.display_name()} {dice_result(b_rolls)}")
        hit = (winner == "a")
    else:
        # Ranged — Sling [dice]
        hit, rolls = sling(total_dice)
        log.append(f"  Ranged attack: {dice_result(rolls)}")

    if not hit:
        log.append(f"  {info('Miss.')} {defender.display_name()} avoids it.")
        return 0, log

    # Calculate wounds
    armor = defender.armor_val()
    type_match = bool(set(dmg_types) & set(defender.armor_types()))
    wounds = dmg - armor - (1 if type_match else 0)

    if wounds <= 0:
        # Armor piercing check — dice pool = weapon AP value
        ap_sling_dice = max(1, weapon.ap if weapon else 1)
        ap_ok, ap_rolls = sling(ap_sling_dice)
        log.append(f"  Armor held — piercing check {dice_result(ap_rolls)}: {'pierce!' if ap_ok else 'no pierce'}")
        if ap_ok:
            wounds = 1
        else:
            return 0, log

    # Graft wound modifiers for defender
    if defender.is_player and defender.session:
        from grafts import apply_incoming_wound_mods
        wounds, graft_log = apply_incoming_wound_mods(
            defender.session.character, wounds, list(dmg_types)
        )
        log.extend(graft_log)

    if wounds <= 0:
        log.append(info("  Grafts absorb the hit — no wounds dealt."))
        return 0, log

    actual, subdued = defender.take_wound(wounds)
    log.append(f"  {adamage(str(actual))} wound(s) to {defender.display_name()}."
               + (" SUBDUED!" if subdued else ""))

    # flak_burster: retaliation if melee wound dealt
    is_melee_hit = weapon is None or DamageType.MELEE in (weapon.damage_types or [])
    if actual > 0 and is_melee_hit and attacker.is_player and attacker.session:
        if defender.is_player and defender.session:
            from grafts import apply_flak_burster
            def _atk_wound(n):
                attacker.session.character.take_wound(n)
            log.extend(apply_flak_burster(defender.session.character, _atk_wound))

    # Awakening check for player characters
    if defender.is_player and defender.session:
        char = defender.session.character
        if char.awakening_pending:
            from awakened import attempt_awakening
            log.extend(attempt_awakening(char))
    return actual, log


# ---------------------------------------------------------------------------
# Combat Session
# ---------------------------------------------------------------------------

class CombatSession:
    def __init__(self, room_id: str) -> None:
        self.room_id = room_id
        self.combatants: list[Combatant] = []
        self.turn_idx: int = 0
        self.round: int = 1
        self.pending_actions: dict[str, tuple[str, str]] = {}  # engram -> (maneuver, action_str)
        self.active = True
        self._waiting: dict[str, asyncio.Event] = {}

    def add_combatant(self, c: Combatant) -> None:
        if not any(x.engram == c.engram for x in self.combatants):
            self.combatants.append(c)

    def remove_combatant(self, engram: str) -> None:
        self.combatants = [c for c in self.combatants if c.engram != engram]

    def active_combatants(self) -> list[Combatant]:
        return [c for c in self.combatants if not c.is_subdued and c.maneuver != "flee"]

    def current_combatant(self) -> Optional[Combatant]:
        active = self.active_combatants()
        if not active:
            return None
        return active[self.turn_idx % len(active)]

    def broadcast(self, msg: str) -> None:
        from world import WORLD
        WORLD.broadcast_room(self.room_id, msg)

    def status_line(self) -> str:
        from ansi import info, player_name, npc_name, damage
        parts = []
        for c in self.combatants:
            name = player_name(c.display_name()) if c.is_player else npc_name(c.display_name())
            if c.is_subdued:
                parts.append(f"{name}{damage('[SUBDUED]')}")
            elif c.maneuver == "flee":
                parts.append(f"{name}[fleeing]")
            else:
                parts.append(f"{name}[{c.maneuver}]")
        return "  Combat: " + " | ".join(parts)

    def is_over(self) -> bool:
        players = [c for c in self.combatants if c.is_player and not c.is_subdued]
        npcs_hostile = [c for c in self.combatants if not c.is_player and not c.is_subdued]
        return len(players) == 0 or len(npcs_hostile) == 0

    async def run(self) -> None:
        """Main combat loop — structured mode. Runs until combat ends."""
        from world import WORLD
        from ansi import warning, success

        self.broadcast(f"\n{warning('--- COMBAT BEGINS (Round 1) ---')}\n")

        while self.active and not self.is_over():
            active = self.active_combatants()
            if not active:
                break

            self.broadcast(self.status_line())

            for idx, combatant in enumerate(active):
                self.turn_idx = idx
                if self.is_over():
                    break

                if combatant.is_player and combatant.session:
                    await self._player_turn(combatant)
                else:
                    await self._npc_turn(combatant)

                await asyncio.sleep(0.1)

            self.round += 1
            if not self.is_over():
                self.broadcast(f"\n  --- Round {self.round} ---")

        # Combat over
        if self.is_over():
            self.active = False
            players_ok = [c for c in self.combatants if c.is_player and not c.is_subdued]
            if players_ok:
                self.broadcast(f"\n{success('--- COMBAT ENDS — Players victorious ---')}\n")
                await self._distribute_loot()
                # Quest triggers for subdued/defeated NPCs
                from quests import advance_quest_check as _aqc
                for npc_c in self.combatants:
                    if not npc_c.is_player and npc_c.is_subdued and npc_c.npc:
                        nid = npc_c.npc.id
                        for player_c in players_ok:
                            if player_c.session:
                                for prefix in ("subdue_", "defeat_", "confront_"):
                                    msgs = await _aqc(player_c.engram, f"{prefix}{nid}")
                                    for m in msgs:
                                        player_c.session.push(m)
            else:
                self.broadcast(f"\n{warning('--- COMBAT ENDS — Players defeated ---')}\n")

        # Clear per-combat graft uses for all player combatants
        from grafts import clear_combat_grafts
        for c in self.combatants:
            if c.is_player and c.session:
                clear_combat_grafts(c.session.character)

        if self.room_id in ACTIVE_COMBATS:
            del ACTIVE_COMBATS[self.room_id]

    async def _player_turn(self, c: Combatant) -> None:
        from ansi import info
        assert c.session is not None
        c.session.push(f"\n{info('Your turn!')} Select: MANEUVER <skirmish|hold|cover|protect <name>|flee>  then ACTION <attack <name>|sync <type> <target>|boost|hinder <name>>")
        c.session.push(f"  (Type your maneuver and action. 'skirmish' is default.)")

        # Wait for player input
        event = asyncio.Event()
        self._waiting[c.engram] = event
        try:
            await asyncio.wait_for(event.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            c.session.push("  (Timed out — defaulting to Skirmish / no action.)")
            c.maneuver = "skirmish"
            return

        maneuver, action_str = self.pending_actions.pop(c.engram, ("skirmish", ""))
        c.maneuver = maneuver

        if action_str:
            log = await self._resolve_action(c, action_str)
            for line in log:
                self.broadcast(line)

    async def _npc_turn(self, c: Combatant) -> None:
        assert c.npc is not None
        npc = c.npc

        # Simple AI
        enemies = [x for x in self.combatants if x.is_player and not x.is_subdued]
        allies  = [x for x in self.combatants if not x.is_player and not x.is_subdued]

        hp_frac = (npc.tough - npc.wounds) / max(1, npc.tough)
        if hp_frac < 0.25 and npc.role not in ("guard", "hostile"):
            c.maneuver = "flee"
            self.broadcast(f"  {npc.name} breaks and runs!")
            return

        if not enemies:
            c.maneuver = "skirmish"
            return

        target = random.choice(enemies)
        c.maneuver = "skirmish"

        # Pick weapon
        weapon = None
        action = f"attack {target.display_name()}"
        log = await self._resolve_action(c, action)
        for line in log:
            self.broadcast(line)

    def submit_action(self, engram: str, maneuver: str, action: str) -> bool:
        """Called by command parser to submit a player's turn choice."""
        self.pending_actions[engram] = (maneuver, action)
        event = self._waiting.pop(engram, None)
        if event:
            event.set()
            return True
        return False

    async def _resolve_action(self, c: Combatant, action_str: str) -> list[str]:
        parts = action_str.lower().split()
        if not parts:
            return []
        cmd = parts[0]

        if cmd == "attack":
            target_name = " ".join(parts[1:]) if len(parts) > 1 else ""
            target = self._find_target(target_name, c)
            if target is None:
                return [f"  No target '{target_name}' found."]
            # Redirect if protected
            target = self._check_protect(target)
            weapon = self._get_weapon(c)
            return self._do_attack(c, target, weapon)

        if cmd == "hinder":
            target_name = " ".join(parts[1:]) if len(parts) > 1 else ""
            target = self._find_target(target_name, c)
            if target is None:
                return [f"  No target found."]
            return self._do_hinder(c, target)

        if cmd == "sync":
            if len(parts) < 3:
                return ["  Usage: sync <spike|reboot|interface> <target>"]
            sync_type = parts[1]
            target_name = " ".join(parts[2:])
            target = self._find_target(target_name, c)
            if target is None:
                return [f"  No target found."]
            from syncs import do_sync
            return await do_sync(c, target, sync_type)

        if cmd == "boost":
            if c.is_player and c.session:
                return [f"  (Use BOOST <booster_name> outside of action context.)"]
            return []

        return [f"  Unknown action: {action_str}"]

    def _find_target(self, name: str, exclude: Combatant) -> Optional[Combatant]:
        name_lower = name.lower()
        for c in self.combatants:
            if c is exclude:
                continue
            if c.display_name().lower().startswith(name_lower):
                return c
        # Default: first enemy
        for c in self.combatants:
            if c.is_player != exclude.is_player and not c.is_subdued:
                return c
        return None

    def _check_protect(self, target: Combatant) -> Combatant:
        for c in self.combatants:
            if c.maneuver == "protect" and c.protect_target == target.engram:
                return c
        return target

    def _get_weapon(self, c: Combatant) -> Optional[Item]:
        if c.is_player and c.session:
            weps = c.session.character.equipped_weapons
            if weps:
                return Item.from_dict(weps[0])
        return None

    def _do_attack(self, attacker: Combatant, defender: Combatant, weapon: Optional[Item]) -> list[str]:
        log = [f"\n  {attacker.display_name()} attacks {defender.display_name()}!"]
        wounds, attack_log = resolve_attack(attacker, defender, weapon)
        log.extend(attack_log)
        # Check gritty talent for player defenders — once per wound received
        if wounds > 0 and defender.is_player and defender.session:
            rank = defender.talent_rank("GRITTY")
            if rank > 0:
                from ansi import dice_result
                for _ in range(wounds):
                    ok, rolls = sling(rank)
                    log.append(f"  Gritty check {dice_result(rolls)}: {'wound ignored!' if ok else 'still hurts.'}")
                    if ok:
                        defender.session.character.heal_wound(1)
                defender.is_subdued = defender.session.character.is_subdued
        return log

    def _do_hinder(self, attacker: Combatant, defender: Combatant) -> list[str]:
        from dice import contest
        from ansi import dice_result, success as asuccess, info
        a_dice = attacker.pillar("body")
        d_dice = defender.pillar("body")
        winner, a_r, b_r = contest(a_dice, d_dice)
        log = [f"\n  {attacker.display_name()} tries to hinder {defender.display_name()}!"]
        log.append(f"  Contest [Body]: {dice_result(a_r)} vs {dice_result(b_r)}")
        if winner == "a":
            defender.hindered = True
            log.append(f"  {asuccess('Success!')} {defender.display_name()} is hindered (-3D on next attack).")
        else:
            log.append(f"  {info('Failed.')} {defender.display_name()} shrugs it off.")
        return log

    async def _distribute_loot(self) -> None:
        from world import WORLD
        import items as items_mod
        for c in self.combatants:
            if not c.is_player and c.is_subdued and c.npc and c.npc.loot_ids:
                room = WORLD.get_room(self.room_id)
                if room:
                    for lid in c.npc.loot_ids:
                        item = items_mod.clone(lid)
                        if item:
                            room.dropped_items.append(item.to_dict())
                import items as _items_mod
                loot_names = [
                    (_items_mod.get(lid).name if _items_mod.get(lid) else lid)
                    for lid in c.npc.loot_ids
                ]
                self.broadcast(f"  {c.npc.name} drops: {', '.join(loot_names)}")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def start_combat(room_id: str, initiators: list[Combatant]) -> CombatSession:
    session = CombatSession(room_id)
    for c in initiators:
        session.add_combatant(c)
    ACTIVE_COMBATS[room_id] = session
    asyncio.create_task(session.run())
    return session


def get_combat(room_id: str) -> Optional[CombatSession]:
    return ACTIVE_COMBATS.get(room_id)
