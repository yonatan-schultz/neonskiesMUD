"""
Neon Skies MUD — main server.
Each player connection is an asyncio task with a shared reader/writer pair.
All mutable world state is guarded by asyncio.Lock where needed.
"""

from __future__ import annotations
import asyncio, hashlib, re, sys, traceback
from typing import Optional

import config, db
from dice import sling, d6
import ansi as A
from world import WORLD
from character import Character, STRAINS, LIFESTYLES, TALENTS_DB
from npc import NPC_REGISTRY, npcs_in_room, find_npc_by_name, load_npcs
from items import load_catalog, clone as item_clone, by_type, ItemType, Item
from combat import ACTIVE_COMBATS, Combatant, start_combat, get_combat
from omninet import ACTIVE_DIVES, start_dive, get_dive, anchor_action, purge_action
from syncs import interface_sync_freeform
from vehicle_chase import ACTIVE_CHASES, start_chase, get_chase
from quests import QUEST_REGISTRY, accept_quest, list_active, advance_quest_check, collect_reward, load_quests, load_campaigns, list_campaign_progress
import tutorial as tutorial_mod
import economy

# Global session map: engram -> PlayerSession
SESSION_MAP: dict[str, "PlayerSession"] = {}

# Party registry: party_leader_engram -> set of member engrams
PARTIES: dict[str, set] = {}
# Pending invites: invitee_engram -> list of leader_engrams
PARTY_INVITES: dict[str, list] = {}


# ---------------------------------------------------------------------------
# Player Session
# ---------------------------------------------------------------------------

class PlayerSession:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        server: "MUDServer",
    ) -> None:
        self.reader = reader
        self.writer = writer
        self.server = server
        self.character: Optional[Character] = None
        self.output_queue: asyncio.Queue = asyncio.Queue()
        self._running = True
        self.in_downtime = False
        self.downtime_event: Optional[asyncio.Event] = None
        self.downtime_choice: str = ""
        self._input_buffer: asyncio.Queue = asyncio.Queue()
        self._waiting_for_input: Optional[asyncio.Event] = None
        self._input_value: str = ""

    # -----------------------------------------------------------------------
    # I/O helpers
    # -----------------------------------------------------------------------

    def push(self, msg: str) -> None:
        """Enqueue a line for output (thread-safe)."""
        self.output_queue.put_nowait(msg + "\r\n")

    async def writeline(self, msg: str) -> None:
        self.writer.write((msg + "\r\n").encode())
        await self.writer.drain()

    async def prompt(self, msg: str = "> ") -> str:
        """Display prompt and read a line of input. Raises EOFError on disconnection."""
        self.writer.write(msg.encode())
        await self.writer.drain()
        try:
            data = await asyncio.wait_for(self.reader.readline(), timeout=300)
            if not data:
                # Empty bytes = EOF / client disconnected
                raise EOFError("Client disconnected")
            return data.decode(errors="replace").strip()
        except asyncio.TimeoutError:
            return ""

    async def _output_loop(self) -> None:
        while self._running:
            try:
                msg = await asyncio.wait_for(self.output_queue.get(), timeout=0.2)
                self.writer.write(msg.encode())
                await self.writer.drain()
            except asyncio.TimeoutError:
                pass
            except Exception:
                break

    # -----------------------------------------------------------------------
    # Main session lifecycle
    # -----------------------------------------------------------------------

    async def run(self) -> None:
        output_task = asyncio.create_task(self._output_loop())
        try:
            await self._login_flow()
            if self.character:
                await self._main_loop()
        except (ConnectionResetError, BrokenPipeError, EOFError):
            pass
        except Exception as e:
            if config.DEBUG:
                traceback.print_exc()
        finally:
            self._running = False
            await self._disconnect()
            output_task.cancel()
            try:
                self.writer.close()
            except Exception:
                pass

    async def _login_flow(self) -> None:
        await self.writeline(A.c(config.GREETING_BANNER, A.BMAGENTA, A.BOLD))
        await self.writeline("")

        while True:
            await self.writeline("  [1] Login   [2] New character   [3] Quit")
            choice = await self.prompt("  > ")

            if choice == "3":
                await self.writeline("  Stay safe out there.")
                self._running = False
                return

            elif choice == "2":
                char = await self._create_character()
                if char:
                    self.character = char
                    SESSION_MAP[char.engram] = self
                    WORLD.add_player(char.engram, char.location)
                    await self.save()
                    await self.writeline(A.success(f"\n  Welcome to Rook City, {char.engram}.\n"))
                    await self._do_look()
                    for line in tutorial_mod.start(char):
                        self.push(line)
                    return

            elif choice == "1":
                engram = await self.prompt("  Engram: ")
                if not engram:
                    continue
                password = await self.prompt("  Password: ")
                if not await db.check_password(engram, _hash_pw(password)):
                    await self.writeline(A.error("  Invalid engram or password."))
                    continue
                data = await db.load_character(engram)
                if data is None:
                    await self.writeline(A.error("  Character data not found."))
                    continue
                self.character = Character.from_dict(data)
                SESSION_MAP[engram] = self
                WORLD.add_player(engram, self.character.location)
                await self.writeline(A.success(f"\n  Welcome back, {engram}.\n"))
                await self._do_look()
                return

    async def _create_character(self) -> Optional[Character]:
        await self.writeline(A.header("  === NEW CHARACTER ==="))

        # Engram
        while True:
            engram = await self.prompt("  Choose your engram (handle): ")
            if not engram or not re.match(r"^[a-zA-Z0-9_\-]{2,20}$", engram):
                await self.writeline(A.error("  2-20 chars, letters/numbers/_ only."))
                continue
            if await db.character_exists(engram):
                await self.writeline(A.error("  That engram is taken."))
                continue
            break

        # Password
        while True:
            pw = await self.prompt("  Set password: ")
            pw2 = await self.prompt("  Confirm password: ")
            if pw != pw2 or len(pw) < 4:
                await self.writeline(A.error("  Passwords must match and be at least 4 chars."))
                continue
            break

        # Premade or custom?
        await self.writeline(A.info("\n  === CHARACTER BUILD ==="))
        await self.writeline("  [1] Premade character — pick a ready-to-play archetype")
        await self.writeline("  [2] Custom build     — choose strain, talents, and gear yourself")
        while True:
            build_choice = (await self.prompt("  Build [1/2]: ")).strip()
            if build_choice in ("1", "2", "premade", "custom"):
                break
            await self.writeline(A.error("  Enter 1 for premade or 2 for custom."))

        if build_choice in ("1", "premade"):
            char = await self._apply_premade(engram, pw)
            return char

        # Strain
        await self.writeline(A.info("\n  === CHOOSE STRAIN ==="))
        strain_names = list(STRAINS.keys())
        for i, name in enumerate(strain_names, 1):
            info = STRAINS[name]
            await self.writeline(f"  [{i}] {A.highlight(name)}: {info['note']}")
        while True:
            s = await self.prompt("  Strain [1-7]: ")
            try:
                idx = int(s) - 1
                if 0 <= idx < len(strain_names):
                    strain = strain_names[idx]
                    break
            except ValueError:
                pass
            await self.writeline(A.error("  Invalid choice."))

        # Base stats (all start at 2)
        char = Character(engram=engram, strain=strain)
        char.mind = 2; char.soul = 2; char.body = 2
        char.cyber = 2; char.tough = 2; char.knack_max = 3; char.knack = 3

        # Apply strain bonuses
        s_data = STRAINS[strain]
        char.tough    += s_data.get("tough", 0)
        char.soul     += s_data.get("soul", 0)
        char.knack_max += s_data.get("knack", 0)
        char.knack     = char.knack_max
        char.cyber    += s_data.get("cyber", 0)
        char.equip_wt_bonus = s_data.get("equip_wt_bonus", 0)
        char.no_neuralnet = s_data.get("no_neuralnet", False)
        char.datastorm_immune = s_data.get("datastorm_immune", False)
        if "dev_pts" in s_data:
            char.dev_pts += s_data["dev_pts"]

        # Distribute DevPts on talents
        await self.writeline(A.info(f"\n  === TALENTS (you have {char.dev_pts} DevPts) ==="))
        await self.writeline("  Each point buys 1 rank in a talent. Type talent name then ranks.")
        talent_names = list(TALENTS_DB.keys())
        for i, t in enumerate(talent_names, 1):
            await self.writeline(f"  [{i:2}] {t}")
        await self.writeline("  Type 'done' when finished.\n")

        remaining = char.dev_pts
        while remaining > 0:
            await self.writeline(f"  DevPts remaining: {remaining}")
            choice = await self.prompt("  Talent name or number (or 'done'): ")
            if choice.lower() == "done":
                break
            # Find talent
            talent = None
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(talent_names):
                    talent = talent_names[idx]
            else:
                matches = [t for t in talent_names if t.lower().startswith(choice.lower())]
                if len(matches) == 1:
                    talent = matches[0]
                elif len(matches) > 1:
                    await self.writeline(f"  Ambiguous: {', '.join(matches[:5])}")
                    continue
            if not talent:
                await self.writeline(A.error("  Unknown talent."))
                continue
            ranks_s = await self.prompt(f"  How many ranks in {talent}? ")
            try:
                ranks = int(ranks_s)
            except ValueError:
                continue
            if ranks < 1 or ranks > remaining:
                await self.writeline(A.error(f"  Can spend 1-{remaining} pts."))
                continue
            current = char.talents.get(talent, 0)
            char.talents[talent] = current + ranks
            remaining -= ranks
            await self.writeline(A.success(f"  {talent} rank {current+ranks}."))

        char.dev_pts = remaining

        # Archetype shortcut (optional — uses remaining DevPts)
        if remaining > 0:
            await self.writeline(A.info(f"\n  === ARCHETYPE PRESET (optional, {remaining} DevPts remaining) ==="))
            archetypes = {
                "1": ("Gunner",  {"FIREARMS (IMMOLATIVE)": 2, "GRITTY": 1}),
                "2": ("Diver",   {"CLEAN CODER": 2, "NETSAGE": 1}),
                "3": ("Blade",   {"CLOSE COMBAT (Melee)": 2, "ATHLETIC": 1}),
                "4": ("Face",    {"SOCIALITE": 2, "CHARISMATIC": 1}),
            }
            for key, (name, _) in archetypes.items():
                await self.writeline(f"  [{key}] {name}")
            await self.writeline("  [0] Skip — keep unspent points")
            preset_choice = await self.prompt("  Archetype > ")
            if preset_choice in archetypes:
                _, preset_talents = archetypes[preset_choice]
                for t, ranks in preset_talents.items():
                    affordable = min(ranks, remaining)
                    if affordable > 0:
                        current = char.talents.get(t, 0)
                        char.talents[t] = current + affordable
                        remaining -= affordable
                        await self.writeline(A.success(f"  {t} rank {current + affordable}."))
                char.dev_pts = remaining

        # Lifestyle
        await self.writeline(A.info("\n  === LIFESTYLE ==="))
        ls_names = list(LIFESTYLES.keys())
        for i, name in enumerate(ls_names, 1):
            ls = LIFESTYLES[name]
            await self.writeline(f"  [{i}] {name} — Upkeep U{ls['upkeep']}/night, {ls['benefit']}")
        while True:
            s = await self.prompt("  Lifestyle [1-4]: ")
            try:
                idx = int(s) - 1
                if 0 <= idx < len(ls_names):
                    char.lifestyle = ls_names[idx]
                    break
            except ValueError:
                pass

        # Starting budget: U2000
        budget = 2000
        await self.writeline(A.info(f"\n  === STARTING GEAR (U{budget} budget) ==="))
        await self.writeline("  Type 'list weapons', 'list armor', 'list boosters', 'buy <name>', or 'done'.")

        spent = 0
        while True:
            await self.writeline(f"  Budget remaining: U{budget - spent}")
            cmd = await self.prompt("  > ")
            parts = cmd.lower().split(None, 1)
            if not parts:
                continue
            if parts[0] == "done":
                break
            if parts[0] == "list":
                cat = parts[1] if len(parts) > 1 else ""
                await self._list_items(cat)
            elif parts[0] == "buy" and len(parts) > 1:
                item_name = parts[1]
                found = self._find_catalog_item(item_name)
                if not found:
                    await self.writeline(A.error(f"  '{item_name}' not found in catalog."))
                    continue
                if spent + found.value > budget:
                    await self.writeline(A.error(f"  Can't afford U{found.value}."))
                    continue
                spent += found.value
                char.add_item(found)
                await self.writeline(A.success(f"  Bought {found.name} (U{found.value})."))
            else:
                await self.writeline("  Commands: list <weapons|armor|boosters|cyphers|gear> | buy <item> | done")

        char.unicreds += (budget - spent)  # carry over unspent

        # Starting cyphers (if Cyber >= 2 and not Null) — count = Mind score
        if char.cyber >= 2 and not char.no_neuralnet:
            cypher_cap = char.mind + char.talent_rank("ONE WITH THE MACHINE")
            avail_cyphers = by_type(ItemType.CYPHER)
            max_starting = cypher_cap
            await self.writeline(A.info(f"\n  === STARTING CYPHERS (choose up to {max_starting}) ==="))
            await self.writeline("  Cyphers are software loaded into your neuralnet. Each active cypher provides a passive bonus.")
            for i, cy in enumerate(avail_cyphers, 1):
                await self.writeline(f"  [{i:2}] {cy.name} — {cy.cypher_effect}")
            await self.writeline("  Type cypher name/number to install, or 'done' to skip.")
            installed_cyphers = 0
            while installed_cyphers < max_starting:
                choice = await self.prompt(f"  Cypher ({installed_cyphers}/{max_starting}) > ")
                if choice.lower() == "done":
                    break
                cypher = None
                if choice.isdigit():
                    idx = int(choice) - 1
                    if 0 <= idx < len(avail_cyphers):
                        cypher = avail_cyphers[idx]
                else:
                    for cy in avail_cyphers:
                        if cy.name.lower().startswith(choice.lower()) or cy.id.lower() == choice.lower():
                            cypher = cy
                            break
                if cypher is None:
                    await self.writeline(A.error("  Not found."))
                    continue
                if cypher.id in char.cyphers:
                    await self.writeline(A.error("  Already installed."))
                    continue
                char.cyphers.append(cypher.id)
                installed_cyphers += 1
                await self.writeline(A.success(f"  {cypher.name} installed."))

        # Starting biografts (if Soul >= 1 and not Null) — count = Soul score
        if char.soul >= 1 and not char.no_neuralnet:
            avail_grafts = by_type(ItemType.BIOGRAFT)
            graft_cap = char.soul + char.talent_rank("ONE WITH THE MACHINE")
            max_grafts = graft_cap
            await self.writeline(A.info(f"\n  === STARTING BIOGRAFTS (choose up to {max_grafts}) ==="))
            await self.writeline("  A biograft is a physical augment grafted to your body.")
            for i, g in enumerate(avail_grafts, 1):
                await self.writeline(f"  [{i:2}] {g.name} — {g.biograft_effect}")
            await self.writeline("  Type name/number to install, or 'done' to skip.")
            installed_grafts = 0
            while installed_grafts < max_grafts:
                choice = await self.prompt(f"  Biograft ({installed_grafts}/{max_grafts}) > ")
                if choice.lower() == "done":
                    break
                graft = None
                if choice.isdigit():
                    idx = int(choice) - 1
                    if 0 <= idx < len(avail_grafts):
                        graft = avail_grafts[idx]
                else:
                    for g in avail_grafts:
                        if g.name.lower().startswith(choice.lower()) or g.id.lower() == choice.lower():
                            graft = g
                            break
                if graft is None:
                    await self.writeline(A.error("  Not found."))
                    continue
                if graft.id in char.biografts:
                    await self.writeline(A.error("  Already installed."))
                    continue
                char.biografts.append(graft.id)
                installed_grafts += 1
                await self.writeline(A.success(f"  {graft.name} installed."))

        # Free starting consumables: 3 boosters + 2 MSM
        from items import clone as clone_item
        for _ in range(3):
            b = clone_item("kickstart")
            if b:
                char.add_item(b)
        char.add_msm(2)
        await self.writeline(A.info("  Starting gear added: 3× Kickstart booster, 2× MSM."))

        # Description / alts
        char.alts = await self.prompt("  Describe your alts/appearance (brief): ")
        char.description = f"A nocturner from Rook City."

        await db.save_character(engram, _hash_pw(pw), char.to_dict())
        return char

    async def _apply_premade(self, engram: str, pw: str) -> Optional[Character]:
        """Load premades.json, let player pick one, build and save the Character."""
        import json as _json, os as _os, copy as _copy
        premades_path = _os.path.join(_os.path.dirname(__file__), "data", "premades.json")
        with open(premades_path) as _f:
            premades: list[dict] = _json.load(_f)

        await self.writeline(A.info("\n  === PREMADE CHARACTERS ==="))
        for i, p in enumerate(premades, 1):
            await self.writeline(f"  [{i}] {A.highlight(p['name'])} — {p['blurb']}")

        while True:
            s = await self.prompt(f"  Choose [1-{len(premades)}]: ")
            try:
                idx = int(s) - 1
                if 0 <= idx < len(premades):
                    template = premades[idx]
                    break
            except ValueError:
                pass
            await self.writeline(A.error("  Invalid choice."))

        await self.writeline(A.success(f"\n  Loading {template['name']}..."))

        # Build character from template
        char = Character(engram=engram, strain=template["strain"])
        char.mind        = template["mind"]
        char.soul        = template["soul"]
        char.body        = template["body"]
        char.cyber       = template["cyber"]
        char.tough       = template["tough"]
        char.knack_max   = template["knack_max"]
        char.knack       = template["knack"]
        char.equip_wt_bonus   = template.get("equip_wt_bonus", 0)
        char.no_neuralnet     = template.get("no_neuralnet", False)
        char.datastorm_immune = template.get("datastorm_immune", False)
        char.dev_pts     = template.get("dev_pts", 0)
        char.lifestyle   = template["lifestyle"]
        char.unicreds    = template["unicreds"]
        char.talents     = dict(template["talents"])
        char.alts        = template.get("alts", "")

        # Gear (unequipped inventory items)
        for gid in template.get("gear_ids", []):
            item = item_clone(gid)
            if item:
                char.add_item(item)

        # Equipped armor
        armor_id = template.get("equipped_armor_id")
        if armor_id:
            armor = item_clone(armor_id)
            if armor:
                char.equipped_armor = armor.to_dict()

        # Equipped weapons
        char.equipped_weapons = []
        for wid in template.get("equipped_weapon_ids", []):
            weapon = item_clone(wid)
            if weapon:
                char.equipped_weapons.append(weapon.to_dict())

        # Cyphers
        char.cyphers = list(template.get("cypher_ids", []))

        # Biografts
        char.biografts = list(template.get("graft_ids", []))

        # Free starting consumables
        for _ in range(3):
            b = item_clone("kickstart")
            if b:
                char.add_item(b)
        char.add_msm(2)
        await self.writeline(A.info("  Starting gear added: 3× Kickstart booster, 2× MSM."))

        # Appearance — offer default or let player override
        await self.writeline(A.info(f"\n  Default alts: {char.alts}"))
        override = await self.prompt("  Override appearance? (leave blank to keep default): ")
        if override.strip():
            char.alts = override.strip()
        char.description = f"A nocturner from Rook City."

        await db.save_character(engram, _hash_pw(pw), char.to_dict())
        await self.writeline(A.success(f"\n  {template['name']} ready. Welcome to Rook City, {engram}."))
        return char

    async def _list_items(self, category: str) -> None:
        from items import all_items, ItemType
        type_map = {
            "weapon": ItemType.WEAPON,
            "weapons": ItemType.WEAPON,
            "armor": ItemType.ARMOR,
            "booster": ItemType.BOOSTER,
            "boosters": ItemType.BOOSTER,
            "cypher": ItemType.CYPHER,
            "cyphers": ItemType.CYPHER,
            "gear": ItemType.GEAR,
        }
        t = type_map.get(category.lower())
        items = by_type(t) if t else all_items()
        for item in items[:30]:
            await self.writeline(f"  U{item.value:5} {item.short_desc()}")

    def _find_catalog_item(self, name: str) -> Optional[Item]:
        from items import all_items
        name_lower = name.lower()
        for item in all_items():
            if item.name.lower().startswith(name_lower) or item.id.lower() == name_lower:
                import copy
                return copy.deepcopy(item)
        return None

    # -----------------------------------------------------------------------
    # Main command loop
    # -----------------------------------------------------------------------

    async def _main_loop(self) -> None:
        while self._running and self.character:
            try:
                line = await self.prompt(A.c("> ", A.DIM))
            except Exception:
                break
            if not line:
                continue
            try:
                await self._handle_command(line.strip())
            except Exception as e:
                self.push(A.error(f"  Error: {e}"))
                if config.DEBUG:
                    traceback.print_exc()

    async def _handle_command(self, line: str) -> None:
        char = self.character
        parts = line.split()
        if not parts:
            return
        cmd = parts[0].lower()
        args = parts[1:]
        rest = " ".join(args)

        # Downtime input interception
        if self.in_downtime and self.downtime_event:
            self.downtime_choice = line
            self.downtime_event.set()
            return

        # Cybernecrosis — character is dead, block all commands except quit
        if getattr(char, "cybernecrosis", False):
            if cmd not in ("quit", "exit", "logout", "who"):
                self.push(A.error("  Your neural architecture has collapsed. You are dead."))
                self.push(A.error("  Type QUIT to disconnect."))
            else:
                await self._do_quit()
            return

        # Dive mode — forward dive commands
        if char.is_diving:
            if cmd in ("dive", "bail", "raid", "duel", "eject", "level"):
                await self._handle_dive_command(cmd, args, rest)
                return
            elif cmd == "anchor":
                diver = args[0] if args else ""
                lines = await anchor_action(self, diver)
                for l in lines:
                    self.push(l)
                await self.save()
                return
            # Allow say/tell/look while diving (body is prone but can speak aloud)

        # Combat mode — forward combat actions
        combat = get_combat(char.location)
        if combat and combat.active:
            combatant = next((c for c in combat.combatants if c.engram == char.engram), None)
            if combatant and cmd in ("maneuver", "attack", "hinder", "sync", "boost", "knack", "deusex"):
                await self._handle_combat_input(combatant, combat, cmd, args, rest)
                return

        # Standard commands
        if cmd in ("look", "l"):
            await self._do_look()
        elif cmd in ("n", "s", "e", "w", "u", "d", "north", "south", "east", "west",
                     "up", "down", "ne", "nw", "se", "sw", "go"):
            direction = args[0] if cmd == "go" and args else cmd
            await self._do_move(direction)
        elif cmd == "who":
            await self._do_who()
        elif cmd == "say":
            await self._do_say(rest)
        elif cmd == "tell":
            if len(args) < 2:
                self.push("  Usage: TELL <engram> <message>")
            else:
                await self._do_tell(args[0], " ".join(args[1:]))
        elif cmd == "talk":
            await self._do_talk(rest)
        elif cmd == "ask":
            # ASK <npc> ABOUT <topic>
            await self._do_ask(args)
        elif cmd in ("sheet", "score", "stat"):
            for line in char.sheet_lines():
                self.push(line)
        elif cmd in ("inventory", "inv", "i"):
            await self._do_inventory()
        elif cmd == "equip":
            await self._do_equip(rest)
        elif cmd == "unequip":
            await self._do_unequip(rest)
        elif cmd == "installgraft":
            await self._do_install_graft(rest)
        elif cmd == "removegraft":
            await self._do_remove_graft(rest)
        elif cmd == "installcypher":
            await self._do_install_cypher(rest)
        elif cmd == "removecypher":
            await self._do_remove_cypher(rest)
        elif cmd == "take":
            await self._do_take(rest)
        elif cmd == "drop":
            await self._do_drop(rest)
        elif cmd == "buy":
            await self._do_buy(rest)
        elif cmd == "sell":
            await self._do_sell(rest)
        elif cmd == "recycle":
            await self._do_recycle(rest)
        elif cmd == "boost":
            await self._do_boost(rest)
        elif cmd == "attack":
            await self._do_attack_initiate(rest)
        elif cmd == "maneuver":
            self.push("  (No active combat. Start one by ATTACKing.)")
        elif cmd == "knack":
            await self._do_knack()
        elif cmd == "deusex":
            await self._do_deus_ex()
        elif cmd == "sync":
            await self._do_sync_freeform(args)
        elif cmd == "startdive":
            await self._do_start_dive(rest)
        elif cmd == "anchor":
            if not args:
                self.push("  Usage: ANCHOR <diver_engram>")
            else:
                lines = await anchor_action(self, args[0])
                for l in lines:
                    self.push(l)
                await self.save()
        elif cmd == "purge":
            if not args:
                self.push("  Usage: PURGE <diver_engram>")
            else:
                lines = await purge_action(self, args[0])
                for l in lines:
                    self.push(l)
                await self.save()
        elif cmd == "hash":
            if len(args) < 2:
                self.push("  Usage: HASH <engram> <message>")
            else:
                await self._do_hash(args[0], " ".join(args[1:]))
        elif cmd in ("empathy", "kineticism", "precognition",
                     "sympatheticism", "telekinesis", "translocation"):
            await self._do_psionic(cmd, args)
        elif cmd in ("medic", "chemist", "rocker", "therapist", "tinkerer"):
            await self._do_msm_talent(cmd, args)
        elif cmd == "sling":
            await self._do_sling_freeform(args)
        elif cmd in ("empflare", "blastpods"):
            await self._do_graft_trigger(cmd)
        elif cmd == "chase":
            if not args:
                self.push("  Usage: CHASE <target_engram>")
            else:
                await self._do_chase(args[0])
        elif cmd in ("floor_it", "swerve", "brakes", "bail") and char.engram in ACTIVE_CHASES:
            chase = get_chase(char.engram)
            if chase:
                if not chase.submit_maneuver(cmd):
                    self.push(A.error(f"  '{cmd}' is not a valid chase maneuver."))
        elif cmd == "npcspawn" and char.engram in ("admin",):
            await self._do_admin_npcspawn(args)
        elif cmd == "setstat" and char.engram in ("admin",):
            await self._do_admin_setstat(args)
        elif cmd in ("jobs", "quests"):
            lines = await list_active(char.engram)
            for l in lines:
                self.push(l)
        elif cmd == "journal":
            lines = await list_campaign_progress(char.engram)
            for l in lines:
                self.push(l)
        elif cmd in ("reputation", "rep"):
            self._do_reputation(args)
        elif cmd == "party":
            await self._do_party(args)
        elif cmd == "tutorial":
            if args and args[0].lower() == "skip":
                for l in tutorial_mod.skip(char):
                    self.push(l)
                await self.save()
            else:
                for l in tutorial_mod.show_commands():
                    self.push(l)
        elif cmd == "accept":
            if not args:
                self.push("  Usage: ACCEPT <quest_id>")
            else:
                ok, msg = await accept_quest(char.engram, args[0])
                self.push(A.success(msg) if ok else A.error(msg))
        elif cmd == "collect":
            if not args:
                self.push("  Usage: COLLECT <quest_id>")
            else:
                ok, msg = await collect_reward(char.engram, args[0], char)
                self.push(A.success(msg) if ok else A.error(msg))
                if ok:
                    await self.save()
        elif cmd == "spend":
            await self._do_spend_devpts(rest)
        elif cmd == "heal":
            await self._do_heal_patcher()
        elif cmd == "downtime":
            await self._do_downtime()
        elif cmd == "board":
            await self._do_bulletin_board()
        elif cmd == "takejob":
            await self._do_take_job(rest)
        elif cmd == "map":
            await self._do_map()
        elif cmd in ("quit", "exit", "logout"):
            self.push(A.info("  Disconnecting. Stay safe, nocturner."))
            await self.save()
            self._running = False
        elif cmd == "help":
            await self._do_help()
        # Admin commands
        elif cmd == "shutdown" and char.engram == "admin":
            self.push(A.warning("  Initiating server shutdown..."))
            asyncio.get_event_loop().stop()
        else:
            self.push(A.error(f"  Unknown command '{cmd}'. Type HELP for a list."))

        # Tutorial hook — fires after every command
        for line in tutorial_mod.on_command(char, cmd):
            self.push(line)
        if char.tutorial_stage == tutorial_mod.COMPLETE:
            await self.save()

    # -----------------------------------------------------------------------
    # Command handlers
    # -----------------------------------------------------------------------

    async def _do_look(self) -> None:
        char = self.character
        room = WORLD.get_room(char.location)
        if room is None:
            self.push(A.error("  You're in the void. This is a bug."))
            return
        for line in room.to_look(char.engram):
            self.push(line)
        # Show dropped items
        if room.dropped_items:
            for d in room.dropped_items:
                self.push(f"  {A.info(Item.from_dict(d).name)} lies here.")
        # Quest investigate triggers (room-based LOOK checks)
        _LOOK_KEYS = {
            "new_horizon_factory": ["investigate_factory", "investigate_nh_storage"],
        }
        for key in _LOOK_KEYS.get(char.location, []):
            for m in await advance_quest_check(char.engram, key):
                self.push(m)

    async def _do_move(self, direction: str) -> None:
        char = self.character
        if char.is_diving:
            self.push(A.error("  Your body is limp — can't move while diving."))
            return
        if char.is_subdued:
            self.push(A.error("  You are subdued. Can't move."))
            return
        combat = get_combat(char.location)
        if combat and combat.active:
            self.push(A.error("  Can't flee that way. Use MANEUVER FLEE in combat."))
            return
        dest = WORLD.move(char.location, direction)
        if dest is None:
            self.push(A.error("  No exit that way."))
            return
        old_room = char.location
        WORLD.remove_player(char.engram, old_room)
        WORLD.broadcast_room(old_room, f"  {A.player_name(char.engram)} leaves {direction}.", char.engram)
        char.location = dest
        WORLD.add_player(char.engram, dest)
        WORLD.broadcast_room(dest, f"  {A.player_name(char.engram)} arrives.", char.engram)
        await self._do_look()
        await self.save()

    async def _do_who(self) -> None:
        self.push(A.separator())
        self.push(A.header("  ONLINE NOCTURNERS"))
        self.push(A.separator())
        for engram, session in SESSION_MAP.items():
            if session.character:
                c = session.character
                room = WORLD.get_room(c.location)
                loc = room.name if room else c.location
                dive = f" [OmniNet L{c.omni_level}]" if c.is_diving else ""
                self.push(f"  {A.player_name(engram):<30} {loc}{dive}")
        self.push(A.separator())

    async def _do_say(self, message: str) -> None:
        char = self.character
        if not message:
            self.push("  Say what?")
            return
        self.push(A.info(f"  You say, \"{message}\""))
        WORLD.broadcast_room(char.location, f"  {A.player_name(char.engram)} says, \"{message}\"", char.engram)

    async def _do_tell(self, target_engram: str, message: str) -> None:
        char = self.character
        target = SESSION_MAP.get(target_engram)
        if target is None:
            self.push(A.error(f"  '{target_engram}' is not online."))
            return
        self.push(A.info(f"  You >> {target_engram}: {message}"))
        target.push(A.info(f"  {char.engram} >> you: {message}"))

    async def _do_talk(self, npc_name: str) -> None:
        char = self.character
        if not npc_name:
            self.push("  Talk to whom? Usage: TALK <npc_name>")
            return
        npc = find_npc_by_name(npc_name, char.location)
        if npc is None:
            self.push(A.error(f"  No one called '{npc_name}' here."))
            return
        # Hostile faction rep (-3) blocks dialogue
        if npc.faction and char.get_rep(npc.faction) <= -3:
            label = char.REP_LABELS.get(char.get_rep(npc.faction), "Hostile")
            self.push(A.error(f'  {npc.name} turns away. "Don\'t push it." [{npc.faction.capitalize()} rep: {label}]'))
            return
        self.push(A.npc_name(f"  [{npc.name}] — {npc.short_desc()}"))
        msg = await self.prompt(f"  You: ")
        if msg:
            reply = await npc.handle_talk(self, msg)
            self.push(A.npc_name(f"  {reply}"))
            # Check quest delivery/interaction completion keys for this NPC
            seen_keys: set[str] = set()
            for q in QUEST_REGISTRY.values():
                for stage in q.stages:
                    key = stage.completion_key
                    if npc.id in key and key not in seen_keys:
                        seen_keys.add(key)
                        for m in await advance_quest_check(char.engram, key):
                            self.push(m)
            await self.save()

    async def _do_ask(self, args: list) -> None:
        # ASK <npc> ABOUT <topic>
        char = self.character
        if len(args) < 3 or args[1].lower() != "about":
            self.push("  Usage: ASK <npc_name> ABOUT <topic>")
            return
        npc_name = args[0]
        topic = " ".join(args[2:])
        npc = find_npc_by_name(npc_name, char.location)
        if npc is None:
            self.push(A.error(f"  '{npc_name}' isn't here."))
            return
        reply = await npc.handle_talk(self, f"Tell me about {topic}.")
        self.push(A.npc_name(f"  {reply}"))

    async def _do_inventory(self) -> None:
        char = self.character
        self.push(A.separator())
        self.push(A.header("  INVENTORY"))
        self.push(A.separator())
        self.push(f"  Unicreds: {A.success('U'+str(char.unicreds))}   MSM: {char.msm}")
        if not char.inventory:
            self.push("  (empty)")
        else:
            for d in char.inventory:
                item = Item.from_dict(d)
                self.push(f"  {item.short_desc()}")
        self.push(A.separator())

    async def _do_equip(self, item_name: str) -> None:
        char = self.character
        item = char.find_item(item_name)
        if item is None:
            self.push(A.error(f"  '{item_name}' not in inventory."))
            return
        if item.item_type == ItemType.ARMOR:
            ok, reason = economy.can_equip_item(char, item)
            if not ok and char.equipped_armor is not None:
                ok = True  # replacing armour counts as same slot
            if not ok:
                self.push(A.error(f"  Cannot equip: {reason}"))
                return
            if char.equipped_armor is not None:
                old = Item.from_dict(char.equipped_armor)
                char.inventory.append(char.equipped_armor)
                self.push(A.info(f"  {old.name} returned to inventory."))
            char.equipped_armor = item.to_dict()
            char.remove_item(item.id)
            self.push(A.success(f"  Equipped {item.name} (AR {item.armor_val})."))
        elif item.item_type == ItemType.WEAPON:
            if len(char.equipped_weapons) >= 2:
                self.push(A.error("  Already holding 2 weapons. Unequip one first."))
                return
            ok, reason = economy.can_equip_item(char, item)
            if not ok:
                self.push(A.error(f"  Cannot equip: {reason}"))
                return
            char.equipped_weapons.append(item.to_dict())
            char.remove_item(item.id)
            self.push(A.success(f"  Equipped {item.name}."))
        else:
            self.push(A.error("  Can only equip weapons and armor."))
        await self.save()

    async def _do_unequip(self, item_name: str) -> None:
        char = self.character
        item_name_lower = item_name.lower()
        # Check armor
        if char.equipped_armor:
            arm = Item.from_dict(char.equipped_armor)
            if arm.name.lower().startswith(item_name_lower):
                char.inventory.append(char.equipped_armor)
                char.equipped_armor = None
                self.push(A.success(f"  Unequipped {arm.name}."))
                await self.save()
                return
        # Check weapons
        for i, wd in enumerate(char.equipped_weapons):
            w = Item.from_dict(wd)
            if w.name.lower().startswith(item_name_lower):
                char.equipped_weapons.pop(i)
                char.inventory.append(wd)
                self.push(A.success(f"  Unequipped {w.name}."))
                await self.save()
                return
        self.push(A.error(f"  '{item_name}' not equipped."))

    async def _do_install_graft(self, item_name: str) -> None:
        char = self.character
        if char.no_neuralnet:
            self.push(A.error("  Nulls have no neuralnet — biografts cannot be installed."))
            return
        if not item_name:
            cap = char.soul + char.talent_rank("ONE WITH THE MACHINE")
            installed = [A.info(i) for i in char.biografts] if char.biografts else ["(none)"]
            self.push(f"  Biografts installed ({len(char.biografts)}/{cap}): {', '.join(installed)}")
            self.push("  Usage: INSTALLGRAFT <item_name>")
            return
        item = char.find_item(item_name)
        if item is None or item.item_type != ItemType.BIOGRAFT:
            self.push(A.error(f"  '{item_name}' not in inventory or not a biograft."))
            return
        cap = char.soul + char.talent_rank("ONE WITH THE MACHINE")
        if len(char.biografts) >= cap:
            self.push(A.error(f"  Biograft capacity full ({cap}). Raise Soul or take ONE WITH THE MACHINE talent."))
            return
        char.remove_item(item.id)
        char.biografts.append(item.id)
        self.push(A.success(f"  {item.name} installed. Effect: {item.biograft_effect}"))
        self.push(f"  Grafts installed: {len(char.biografts)}/{cap}")
        await self.save()

    async def _do_remove_graft(self, item_name: str) -> None:
        char = self.character
        if not item_name:
            self.push("  Usage: REMOVEGRAFT <graft_id>")
            return
        from items import get as item_get
        name_lower = item_name.lower()
        found = None
        for gid in char.biografts:
            proto = item_get(gid)
            if proto and (proto.name.lower().startswith(name_lower) or gid.lower() == name_lower):
                found = gid
                break
        if not found:
            self.push(A.error(f"  '{item_name}' not installed as a biograft."))
            return
        char.biografts.remove(found)
        proto = item_get(found)
        from items import clone as _graft_clone
        restored = _graft_clone(found)
        if restored:
            char.add_item(restored)
        self.push(A.success(f"  {proto.name if proto else found} removed and returned to inventory."))
        await self.save()

    async def _do_install_cypher(self, item_name: str) -> None:
        char = self.character
        if char.no_neuralnet:
            self.push(A.error("  Nulls have no neuralnet — cyphers cannot be installed."))
            return
        if not item_name:
            cap = char.mind + char.talent_rank("ONE WITH THE MACHINE")
            installed = [A.info(i) for i in char.cyphers] if char.cyphers else ["(none)"]
            self.push(f"  Cyphers installed ({len(char.cyphers)}/{cap}): {', '.join(installed)}")
            self.push("  Usage: INSTALLCYPHER <item_name>")
            return
        item = char.find_item(item_name)
        if item is None or item.item_type != ItemType.CYPHER:
            self.push(A.error(f"  '{item_name}' not in inventory or not a cypher."))
            return
        cap = char.mind + char.talent_rank("ONE WITH THE MACHINE")
        if len(char.cyphers) >= cap:
            self.push(A.error(f"  Cypher capacity full ({cap}). Raise Mind or take ONE WITH THE MACHINE talent."))
            return
        char.remove_item(item.id)
        char.cyphers.append(item.id)
        self.push(A.success(f"  {item.name} loaded. Effect: {item.cypher_effect}"))
        self.push(f"  Cyphers installed: {len(char.cyphers)}/{cap}")
        await self.save()

    async def _do_remove_cypher(self, item_name: str) -> None:
        char = self.character
        if not item_name:
            self.push("  Usage: REMOVECYPHER <cypher_id>")
            return
        from items import get as item_get, clone as item_clone
        name_lower = item_name.lower()
        found = None
        for cid in char.cyphers:
            proto = item_get(cid)
            if proto and (proto.name.lower().startswith(name_lower) or cid.lower() == name_lower):
                found = cid
                break
        if not found:
            self.push(A.error(f"  '{item_name}' not installed as a cypher."))
            return
        char.cyphers.remove(found)
        restored = item_clone(found)
        if restored:
            char.add_item(restored)
        proto = item_get(found)
        self.push(A.success(f"  {proto.name if proto else found} unloaded and returned to inventory."))
        await self.save()

    async def _do_take(self, item_name: str) -> None:
        char = self.character
        room = WORLD.get_room(char.location)
        if not room:
            return
        name_lower = item_name.lower()
        for i, d in enumerate(room.dropped_items):
            item = Item.from_dict(d)
            if item.name.lower().startswith(name_lower):
                room.dropped_items.pop(i)
                char.add_item(item)
                self.push(A.success(f"  You pick up {item.name}."))
                WORLD.broadcast_room(char.location, f"  {char.engram} picks up {item.name}.", char.engram)
                await self.save()
                return
        self.push(A.error(f"  '{item_name}' not found here."))

    async def _do_drop(self, item_name: str) -> None:
        char = self.character
        item = char.find_item(item_name)
        if item is None:
            self.push(A.error(f"  '{item_name}' not in inventory."))
            return
        char.remove_item(item.id)
        room = WORLD.get_room(char.location)
        if room:
            room.dropped_items.append(item.to_dict())
        self.push(A.success(f"  You drop {item.name}."))
        WORLD.broadcast_room(char.location, f"  {char.engram} drops {item.name}.", char.engram)
        await self.save()

    async def _do_buy(self, item_name: str) -> None:
        char = self.character
        npcs = npcs_in_room(char.location)
        vendors = [n for n in npcs if n.sells]
        if not vendors:
            self.push(A.error("  No vendor here."))
            return
        vendor = vendors[0]
        reply = await vendor.handle_buy(self, item_name)
        self.push(reply)

    async def _do_sell(self, item_name: str) -> None:
        char = self.character
        item = char.find_item(item_name)
        if item is None:
            self.push(A.error(f"  '{item_name}' not in inventory."))
            return
        npcs = npcs_in_room(char.location)
        vendors = [n for n in npcs if n.sells]
        if not vendors:
            self.push(A.error("  No vendor here to sell to."))
            return
        sell_val = economy.sell_value(item, char)
        char.remove_item(item.id)
        char.unicreds += sell_val
        self.push(A.success(f"  Sold {item.name} for U{sell_val}. Total: U{char.unicreds}."))
        await self.save()

    async def _do_recycle(self, item_name: str) -> None:
        """RECYCLE <item> — pay U10, compress item into WT worth of MSM (carry cap 5)."""
        char = self.character
        if not item_name:
            self.push(A.info(f"  Usage: RECYCLE <item>  (costs U10; converts item WT → MSM; carry cap {char.MSM_CARRY_CAP})"))
            return
        item = char.find_item(item_name)
        if item is None:
            self.push(A.error(f"  '{item_name}' not in inventory."))
            return
        cost = 10
        if char.unicreds < cost:
            self.push(A.error(f"  Recycler costs U{cost}. You have U{char.unicreds}."))
            return
        msm_yield = max(1, item.wt)
        space = char.MSM_CARRY_CAP - char.msm
        if space <= 0:
            self.push(A.error(f"  MSM carry limit reached ({char.msm}/{char.MSM_CARRY_CAP})."))
            return
        actual = char.add_msm(msm_yield)
        char.unicreds -= cost
        char.remove_item(item.id)
        self.push(A.success(
            f"  Recycled {item.name} → +{actual} MSM (yield capped at carry limit). "
            f"MSM: {char.msm}/{char.MSM_CARRY_CAP}. -U{cost}."
        ))
        await self.save()

    async def _do_boost(self, booster_name: str) -> None:
        char = self.character
        if char.booster_saturation >= 3:
            self.push(A.error("  Booster saturation maxed. Wait for one to wear off."))
            return
        item = char.find_item(booster_name)
        if item is None or item.item_type != ItemType.BOOSTER:
            self.push(A.error(f"  '{booster_name}' not found or not a booster."))
            return
        char.remove_item(item.id)
        char.booster_saturation += item.booster_saturation
        self.push(A.success(f"  You take {item.name}. {item.booster_effect}"))
        # blood_buddy graft: heal 1 wound on booster use
        from grafts import on_booster_use
        for line in on_booster_use(char):
            self.push(line)
        asyncio.create_task(self._booster_wearoff(item))
        await self.save()

    async def _booster_wearoff(self, item: Item) -> None:
        await asyncio.sleep(600)  # 10 minutes real time = ~10 minutes in-game
        if not self.character or not self._running:
            return
        char = self.character
        char.booster_saturation = max(0, char.booster_saturation - item.booster_saturation)
        self.push(A.warning(f"  {item.name} is wearing off..."))
        # Junkie talent check
        rank = char.talent_rank("JUNKIE")
        if rank > 0:
            ok, rolls = sling(rank * 2)
            from ansi import dice_result
            self.push(f"  Junkie check {dice_result(rolls)}: {'no side-effects' if ok else 'side-effects!'}")
            if ok:
                return
        # System shock side effect
        st = char.add_system_shock()
        self.push(A.error(f"  Side effects! System shock: {st}."))

    async def _do_attack_initiate(self, target_name: str) -> None:
        char = self.character
        room = WORLD.get_room(char.location)
        if not room:
            return
        # Find target NPC
        npc = find_npc_by_name(target_name, char.location)
        target_session = SESSION_MAP.get(target_name)  # player target

        if npc is None and target_session is None:
            self.push(A.error(f"  '{target_name}' not here."))
            return

        combat = get_combat(char.location)
        if combat and combat.active:
            self.push(A.error("  Combat already in progress here!"))
            return

        # Build combatants
        attacker_c = Combatant(
            engram=char.engram,
            is_player=True,
            session=self,
        )
        combatants = [attacker_c]

        if npc:
            npc_c = Combatant(engram=npc.id, is_player=False, npc=npc)
            combatants.append(npc_c)
            # Add other players in the room on player side
            for eng in list(room.players):
                if eng != char.engram and eng in SESSION_MAP:
                    other = SESSION_MAP[eng]
                    if other.character and not other.character.is_subdued:
                        combatants.append(Combatant(engram=eng, is_player=True, session=other))
        elif target_session:
            combatants.append(Combatant(
                engram=target_name, is_player=True, session=target_session
            ))

        await start_combat(char.location, combatants)

    async def _handle_combat_input(
        self, combatant: Combatant, combat: "CombatSession", cmd: str, args: list, rest: str
    ) -> None:
        char = self.character

        if cmd == "knack":
            await self._do_knack()
            return
        if cmd == "deusex":
            await self._do_deus_ex()
            return
        if cmd == "boost":
            await self._do_boost(rest)
            return

        # Parse maneuver and action
        if cmd == "maneuver":
            maneuver = args[0].lower() if args else "skirmish"
            protect_target = args[1] if maneuver == "protect" and len(args) > 1 else ""
            combatant.maneuver = maneuver
            combatant.protect_target = protect_target
            self.push(A.info(f"  Maneuver set to: {maneuver}"))
            # Submit with empty action (player will follow up)
            combat.submit_action(char.engram, maneuver, "")
            return

        # attack / hinder / sync with maneuver defaulting to skirmish
        action_str = f"{cmd} {rest}".strip()
        maneuver = "skirmish"
        combat.submit_action(char.engram, maneuver, action_str)

    async def _do_knack(self) -> None:
        char = self.character
        if char.knack <= 0:
            self.push(A.error("  No Knack points remaining."))
            return
        char.knack -= 1
        self.push(A.success(f"  Knack spent. +2D on next Sling. ({char.knack}/{char.knack_max} remaining)"))
        await self.save()

    async def _do_deus_ex(self) -> None:
        char = self.character
        if not char.deus_ex and char.deus_ex_bonus == 0:
            self.push(A.error("  No Deus Ex point remaining."))
            return
        if char.deus_ex:
            char.deus_ex = False
        else:
            char.deus_ex_bonus -= 1
        self.push(A.success("  Deus Ex invoked! Re-attempt your last failed Sling."))
        await self.save()

    async def _do_sync_freeform(self, args: list) -> None:
        char = self.character
        if char.no_neuralnet:
            self.push(A.error("  Nulls cannot sync."))
            return
        if len(args) < 1:
            self.push("  Usage: SYNC <device_description> [environment: appliance|residential|public|corporate|government]")
            self.push("  (In a hardened node room, the node is the device. No env needed.)")
            return
        room = WORLD.get_room(char.location)
        hardened = room.hardened_node if room else False
        if hardened:
            device = "server node"
            env = "corporate"
        else:
            device = args[0]
            env = args[1] if len(args) > 1 else "public"
        ok, log = await interface_sync_freeform(char, device, env, hardened=hardened)
        for l in log:
            self.push(l)
        if ok:
            # Check all interface/sync quest keys relevant to this room
            room_prefix = char.location.split("_")[0]
            seen_sync_keys: set[str] = set()
            for q in QUEST_REGISTRY.values():
                for stage in q.stages:
                    key = stage.completion_key
                    if key.startswith(("interface_", "sync_")) and room_prefix in key and key not in seen_sync_keys:
                        seen_sync_keys.add(key)
                        for m in await advance_quest_check(char.engram, key):
                            self.push(m)
        await self.save()

    async def _do_start_dive(self, seed: str) -> None:
        char = self.character
        room = WORLD.get_room(char.location)
        if room and not room.omni_node:
            self.push(A.error("  No OmniNet connection available here."))
            return
        if not seed:
            seed = await self.prompt("  Enter dive seed (hash/address/target info): ")
        if not seed:
            self.push(A.error("  A seed is required to dive."))
            return
        ds = await start_dive(self, seed)
        if ds is None:
            self.push(A.error("  Cannot dive — no neuralnet (Null) or already diving."))

    async def _handle_dive_command(self, cmd: str, args: list, rest: str) -> None:
        char = self.character
        ds = get_dive(char.engram)
        if ds is None:
            self.push(A.error("  You are not diving."))
            return
        if cmd == "level":
            from omninet import LEVEL_NAMES, LEVEL_DESCS
            self.push(A.omni(f"  Level {ds.level}: {LEVEL_NAMES.get(ds.level,'?')}"))
            self.push(A.info(f"  {LEVEL_DESCS.get(ds.level,'')}"))
            if ds.dark_horse_level is not None:
                self.push(A.warning(f"  Dark Horse is at Level {ds.dark_horse_level}."))
        elif cmd == "dive":
            await ds.maneuver_dive()
        elif cmd == "bail":
            await ds.maneuver_bail()
        elif cmd == "raid":
            await ds.maneuver_raid(rest)
            # Check quest progress
            if rest:
                msgs = await advance_quest_check(char.engram, f"raid_{ds.level}_{rest.replace(' ','_').lower()}")
                for m in msgs:
                    self.push(m)
            # secNet news: level 2 Raid returns a news item
            if ds.level == 2:
                import json as _json, os as _os, random as _random
                news_path = _os.path.join(_os.path.dirname(__file__), "data", "secnet_news.json")
                try:
                    with open(news_path) as _f:
                        news_items = _json.load(_f)
                    if news_items:
                        item = _random.choice(news_items)
                        self.push(A.info(f"\n  [secNet intercept] {item['headline']}"))
                        self.push(A.info(f"  {item['body']}"))
                except Exception:
                    pass
        elif cmd == "duel":
            target = args[0] if args else ""
            await ds.maneuver_duel(target)
        elif cmd == "eject":
            await ds.maneuver_eject()
        await self.save()

    async def _do_heal_patcher(self) -> None:
        char = self.character
        npcs = npcs_in_room(char.location)
        patchers = [n for n in npcs if n.role == "patcher"]
        if not patchers:
            self.push(A.error("  No patcher here. Try a clinic."))
            return
        reply = await patchers[0].handle_heal(self)
        self.push(reply)

    async def _do_downtime(self) -> None:
        from downtime import run_downtime
        results = await run_downtime(self)
        for line in results:
            self.push(line)

    async def _do_bulletin_board(self) -> None:
        char = self.character
        if not char.is_diving:
            self.push(A.error("  The bulletin boards are on the OmniNet. STARTDIVE first."))
            return
        ds = get_dive(char.engram)
        level = ds.level if ds else 0
        if level < 1:
            self.push(A.error("  Dive to underNet (level 1) to view the public board."))
            return

        # underNet (1-2): public jobs
        jobs = await db.list_jobs(1)
        self.push(A.omni("  === BULLETIN BOARD — PUBLIC ==="))
        if not jobs:
            self.push("  (No postings currently.)")
        for j in jobs:
            taken = f" [{A.warning('TAKEN')}]" if j.get("taken_by") else ""
            self.push(f"  [{j['id']}] {j.get('title','?')} — U{j.get('reward',0)}{taken}")
            self.push(f"       {j.get('description','...')}")

        # darkNet (3+): broker-only listings
        if level >= 3:
            broker_jobs = await db.list_jobs(3)
            self.push(A.omni("\n  === DARKNET BROKER BOARD ==="))
            if not broker_jobs:
                self.push("  (No broker postings available.)")
            for j in broker_jobs:
                taken = f" [{A.warning('TAKEN')}]" if j.get("taken_by") else ""
                self.push(f"  [{j['id']}] {j.get('title','?')} — U{j.get('reward',0)}{taken} [BROKER]")
                self.push(f"       {j.get('description','...')}")

    async def _do_take_job(self, job_id: str) -> None:
        char = self.character
        if not job_id:
            self.push("  Usage: TAKEJOB <job_id>")
            return
        ok = await db.take_job(job_id, char.engram)
        if ok:
            # Also start associated quest if mapped
            q = QUEST_REGISTRY.get(job_id)
            if q:
                await accept_quest(char.engram, job_id)
                self.push(A.success(f"  Job accepted: {job_id}. Objective: {q.stages[0].objective if q.stages else '?'}"))
            else:
                self.push(A.success(f"  Job {job_id} taken. Check your contact for details."))
        else:
            self.push(A.error(f"  Job '{job_id}' unavailable."))

    async def _do_spend_devpts(self, talent_name: str) -> None:
        char = self.character
        if not talent_name:
            self.push(f"  DevPts: {char.dev_pts}. Usage: SPEND <talent_name>")
            for t, desc in TALENTS_DB.items():
                self.push(f"  {t}: {desc}")
            return
        talent = None
        for t in TALENTS_DB:
            if t.lower().startswith(talent_name.lower()):
                talent = t
                break
        if not talent:
            self.push(A.error(f"  Unknown talent '{talent_name}'."))
            return
        if char.dev_pts < 1:
            self.push(A.error("  No DevPts remaining."))
            return
        char.dev_pts -= 1
        current = char.talents.get(talent, 0)
        char.talents[talent] = current + 1
        self.push(A.success(f"  {talent} is now Rank {current+1}. DevPts left: {char.dev_pts}"))
        await self.save()

    async def _do_map(self) -> None:
        self.push(A.info("  === ROOK CITY DISTRICTS ==="))
        districts = {}
        for room in WORLD.rooms.values():
            districts.setdefault(room.district, []).append(room.name)
        for dist, names in sorted(districts.items()):
            self.push(f"  {A.highlight(dist)}")
            for n in names[:5]:
                self.push(f"    · {n}")
            if len(names) > 5:
                self.push(f"    ... and {len(names)-5} more")

    async def _do_hash(self, target_engram: str, message: str) -> None:
        """Send an encrypted message — appears tagged as [HASH] to both parties."""
        char = self.character
        target = SESSION_MAP.get(target_engram)
        if target is None:
            self.push(A.error(f"  '{target_engram}' is not online."))
            return
        import hashlib as _hl
        tag = _hl.md5(f"{char.engram}{target_engram}{message}".encode()).hexdigest()[:8]
        self.push(A.info(f"  [HASH:{tag}] >> {target_engram}: {message}"))
        target.push(A.info(f"  [HASH:{tag}] {char.engram} >> you: {message}"))

    async def _do_psionic(self, talent: str, args: list[str]) -> None:
        """Dispatch psionic talent commands (Awakened only)."""
        from psionics import (
            use_empathy, use_kineticism, use_precognition,
            use_sympatheticism, use_telekinesis, use_translocation,
        )
        char = self.character

        if talent == "empathy":
            log = use_empathy(char)

        elif talent == "kineticism":
            if not args:
                self.push("  Usage: KINETICISM <target>")
                return
            result = use_kineticism(char, args[0])
            # result is (log, ok, rank) when successful, else list[str]
            if isinstance(result, tuple):
                log, ok, dmg = result
                if ok:
                    # Apply damage to NPC in combat
                    from combat import get_combat
                    cs = get_combat(char.location)
                    if cs:
                        target_name = args[0].lower()
                        for c in cs.combatants:
                            if c.display_name().lower() == target_name:
                                c.take_wound(dmg)
                                cs.broadcast(f"  {c.display_name()} takes {dmg} kinetic wound(s)!")
                                break
            else:
                log = result

        elif talent == "precognition":
            log = use_precognition(char)

        elif talent == "sympatheticism":
            target_char = None
            if args:
                # Find the target character in the same room
                for session in SESSION_MAP.values():
                    if session.character.engram.lower() == args[0].lower() and \
                       session.character.location == char.location:
                        target_char = session.character
                        break
            log = use_sympatheticism(char, target_char)

        elif talent == "telekinesis":
            obj_desc = " ".join(args) if args else "an object"
            log = use_telekinesis(char, obj_desc)

        elif talent == "translocation":
            log = use_translocation(char, args)
            # Move caster to a nearby room
            if log and any("blink" in l for l in log):
                room = WORLD.get_room(char.location)
                if room and room.exits:
                    import random as _rnd
                    old_location = char.location
                    dest = _rnd.choice(list(room.exits.values()))
                    WORLD.remove_player(char.engram, old_location)
                    WORLD.broadcast_room(old_location, f"  {A.player_name(char.engram)} vanishes!")
                    char.location = dest
                    WORLD.add_player(char.engram, dest)
                    WORLD.broadcast_room(dest,
                        f"  {A.player_name(char.engram)} blinks into existence!", char.engram)
        else:
            log = [f"  Unknown psionic: {talent}"]

        for line in log:
            self.push(line)
        await self.save()

    async def _do_msm_talent(self, cmd: str, args: list[str]) -> None:
        """Dispatch MSM-consuming talent actions."""
        from talent_actions import (
            use_field_medic, use_chemist, use_rocker, use_therapist, use_tinkerer,
        )
        char = self.character
        target_engram = args[0] if args else None
        if cmd == "medic":
            target = SESSION_MAP.get(target_engram) if target_engram else None
            target_char = target.character if target else char
            log = use_field_medic(char, target_char)
        elif cmd == "chemist":
            log = use_chemist(char)
        elif cmd == "rocker":
            log = use_rocker(char, SESSION_MAP)
        elif cmd == "therapist":
            target = SESSION_MAP.get(target_engram) if target_engram else None
            target_char = target.character if target else char
            log = use_therapist(char, target_char)
        elif cmd == "tinkerer":
            item_name = " ".join(args) if args else ""
            log = use_tinkerer(char, item_name)
        else:
            log = [f"  Unknown talent action: {cmd}"]
        for line in log:
            self.push(line)
        await self.save()

    async def _do_sling_freeform(self, args: list[str]) -> None:
        """SLING <pillar> [description] — freeform sling with applicable graft/talent bonuses."""
        char = self.character
        if not args:
            self.push("  Usage: SLING <mind|soul|body> [description]")
            self.push("  Example: SLING body athletic jump   SLING mind perception spot the guard")
            return
        pillar = args[0].lower()
        if pillar not in ("mind", "soul", "body"):
            self.push(A.error("  Pillar must be mind, soul, or body."))
            return
        desc = " ".join(args[1:]).lower() if len(args) > 1 else ""
        from grafts import (athletic_bonus, stealth_bonus, social_bonus,
                            perception_bonus, disguise_bonus, mind_sling_bonus,
                            sling_bonus_when_knackless)
        from ansi import dice_result
        bonus = 0
        bonus_notes = []
        # Pillar-specific graft bonuses
        if pillar == "body" and any(w in desc for w in ("athletic", "jump", "climb", "run", "sprint", "swim")):
            b = athletic_bonus(char)
            if b: bonus += b; bonus_notes.append(f"explosive_knee_braces +{b}D")
        if any(w in desc for w in ("stealth", "hide", "sneak", "conceal")):
            b = stealth_bonus(char)
            if b: bonus += b; bonus_notes.append(f"enviromelder +{b}D")
        if any(w in desc for w in ("social", "charm", "persuade", "intimidate", "negotiate")):
            b = social_bonus(char)
            if b: bonus += b; bonus_notes.append(f"vanity_mod +{b}D")
        if any(w in desc for w in ("perception", "spot", "detect", "search", "notice")):
            b = perception_bonus(char)
            if b: bonus += b; bonus_notes.append(f"watchdog_servo +{b}D")
        if any(w in desc for w in ("disguise", "impersonate", "impersonation")):
            b = disguise_bonus(char)
            if b: bonus += b; bonus_notes.append(f"masque +{b}D")
        if pillar == "mind":
            b = mind_sling_bonus(char)
            if b: bonus += b; bonus_notes.append(f"synapse_weave +{b}D")
        # Universal: adrenadendrites (knack=0)
        b = sling_bonus_when_knackless(char)
        if b: bonus += b; bonus_notes.append(f"adrenadendrites +{b}D")
        # Rocker bonus: consumed on next sling
        rocker = getattr(char, "rocker_bonus", 0)
        if rocker:
            bonus += rocker
            bonus_notes.append(f"rocker +{rocker}D")
            char.rocker_bonus = 0
        pool = char.sling_pool(pillar) + bonus
        if pool <= 0:
            self.push(A.error(f"  {pillar.capitalize()} score is 0 — cannot sling."))
            return
        ok, rolls = sling(pool)
        note = " | ".join(bonus_notes)
        self.push(f"  Sling [{pillar.capitalize()} {pool}D{' — '+note if note else ''}]: {dice_result(rolls)} — {'SUCCESS' if ok else 'FAIL'}")
        await self.save()

    async def _do_graft_trigger(self, cmd: str) -> None:
        """EMPFLARE / BLASTPODS — manually trigger combat/downtime graft effects."""
        char = self.character
        from grafts import check_emp_flare, check_blast_pods
        from npc import npcs_in_room
        # Collect targets: other players in room + hostile NPCs
        room_sessions = [s for s in SESSION_MAP.values()
                         if s is not self and s.character and s.character.location == char.location]
        room_npcs = [n for n in npcs_in_room(char.location) if not n.is_subdued]
        if cmd == "empflare":
            player_targets = [s.character for s in room_sessions]
            log = check_emp_flare(char, player_targets)
        else:  # blastpods
            player_targets = [s.character for s in room_sessions]
            log = check_blast_pods(char, player_targets)
        for line in log:
            self.push(line)
        await self.save()

    def _do_reputation(self, args: list[str]) -> None:
        """REPUTATION [faction] — show faction standing."""
        char = self.character
        self.push(A.separator())
        self.push(A.header("  FACTION REPUTATION"))
        self.push(A.separator())
        for faction in char.FACTIONS:
            rep = char.get_rep(faction)
            label = char.REP_LABELS.get(rep, "Neutral")
            bar = ("+" * max(0, rep)) + ("-" * max(0, -rep))
            self.push(f"  {faction.capitalize():12} [{bar:^6}] {label} ({rep:+d})")
        self.push("")
        self.push(A.info("  Reputation improves through missions, aid, and faction loyalty."))
        self.push(A.info("  High rep: discounts, quest access, NPC goodwill."))
        self.push(A.info("  Low rep: vendor refusals, hostile patrols, job lockouts."))

    async def _do_party(self, args: list[str]) -> None:
        """PARTY <create|invite <engram>|accept|leave|list> — manage party."""
        char = self.character
        sub = args[0].lower() if args else "list"

        if sub == "create":
            if any(char.engram in members for members in PARTIES.values()):
                self.push(A.error("  Already in a party. PARTY LEAVE first."))
                return
            PARTIES[char.engram] = {char.engram}
            self.push(A.success(f"  Party created. You are the leader."))
            self.push(A.info("  Use PARTY INVITE <engram> to add members."))

        elif sub == "invite":
            if len(args) < 2:
                self.push("  Usage: PARTY INVITE <engram>")
                return
            target_engram = args[1]
            # Find the party this player leads
            if char.engram not in PARTIES:
                self.push(A.error("  You are not a party leader. PARTY CREATE first."))
                return
            target = SESSION_MAP.get(target_engram)
            if target is None:
                self.push(A.error(f"  {target_engram} is not online."))
                return
            if char.engram not in PARTY_INVITES.get(target_engram, []):
                PARTY_INVITES.setdefault(target_engram, []).append(char.engram)
            self.push(A.info(f"  Invite sent to {target_engram}."))
            target.push(A.info(f"  {char.engram} invites you to their party. Type PARTY ACCEPT to join."))

        elif sub == "accept":
            pending = PARTY_INVITES.pop(char.engram, [])
            # Find the first invite from a still-valid party
            leader = next((l for l in pending if l in PARTIES), None)
            if leader is None:
                self.push(A.error("  No pending party invite."))
                return
            # Leave any current party, notifying old leader
            for ldr, members in list(PARTIES.items()):
                if char.engram in members and ldr != char.engram:
                    members.discard(char.engram)
                    old_leader_session = SESSION_MAP.get(ldr)
                    if old_leader_session:
                        old_leader_session.push(A.info(f"  {char.engram} left to join another party."))
            PARTIES[leader].add(char.engram)
            self.push(A.success(f"  You joined {leader}'s party."))
            leader_session = SESSION_MAP.get(leader)
            if leader_session:
                leader_session.push(A.info(f"  {char.engram} joined the party."))
            # Notify other members
            for m in PARTIES[leader]:
                if m not in (char.engram, leader):
                    s = SESSION_MAP.get(m)
                    if s:
                        s.push(A.info(f"  {char.engram} joined the party."))

        elif sub == "leave":
            left = False
            for ldr, members in list(PARTIES.items()):
                if char.engram in members:
                    members.discard(char.engram)
                    left = True
                    if ldr == char.engram:
                        # Leader left — disband
                        for m in list(members):
                            s = SESSION_MAP.get(m)
                            if s:
                                s.push(A.warning("  Party leader left — party disbanded."))
                        del PARTIES[ldr]
                    else:
                        s = SESSION_MAP.get(ldr)
                        if s:
                            s.push(A.info(f"  {char.engram} left the party."))
                    break
            self.push(A.info("  You left the party." if left else "  You are not in a party."))

        else:  # list
            # Find player's party
            for ldr, members in PARTIES.items():
                if char.engram in members:
                    self.push(A.separator())
                    self.push(A.header(f"  PARTY  (leader: {ldr})"))
                    self.push(A.separator())
                    for m in members:
                        s = SESSION_MAP.get(m)
                        status = ""
                        if s:
                            c = s.character
                            status = f"W:{c.wounds}/{c.tough}  B:{c.burn}/{c.cyber}  @{c.location}"
                        self.push(f"  {'*' if m == ldr else ' '} {m:20} {status}")
                    return
            self.push(A.info("  You are not in a party. PARTY CREATE to start one."))

    async def _do_chase(self, target_engram: str) -> None:
        """Start a vehicle chase."""
        char = self.character
        if char.engram in ACTIVE_CHASES:
            self.push(A.error("  You are already in a chase."))
            return
        await start_chase(self, target_engram)

    async def _do_admin_npcspawn(self, args: list) -> None:
        """NPCSPAWN <npc_id> <room_id> — admin command."""
        if len(args) < 2:
            self.push("  Usage: NPCSPAWN <npc_id> <room_id>")
            return
        npc_id, room_id = args[0], args[1]
        npc = NPC_REGISTRY.get(npc_id)
        room = WORLD.get_room(room_id)
        if npc is None:
            self.push(A.error(f"  NPC '{npc_id}' not found."))
            return
        if room is None:
            self.push(A.error(f"  Room '{room_id}' not found."))
            return
        npc.current_room = room_id
        if npc_id not in room.npc_ids:
            room.npc_ids.append(npc_id)
        self.push(A.success(f"  [ADMIN] {npc.name} moved to {room.name}."))

    async def _do_admin_setstat(self, args: list) -> None:
        """SETSTAT <engram> <stat> <value> — admin command."""
        if len(args) < 3:
            self.push("  Usage: SETSTAT <engram> <stat> <value>")
            return
        target_engram, stat, value_s = args[0], args[1].lower(), args[2]
        try:
            value = int(value_s)
        except ValueError:
            self.push(A.error("  Value must be an integer."))
            return
        target_session = SESSION_MAP.get(target_engram)
        if target_session is None or target_session.character is None:
            self.push(A.error(f"  '{target_engram}' is not online."))
            return
        c = target_session.character
        valid_stats = ("mind", "soul", "body", "cyber", "tough", "knack", "knack_max",
                       "wounds", "burn", "unicreds", "dev_pts")
        if stat not in valid_stats:
            self.push(A.error(f"  Unknown stat. Valid: {', '.join(valid_stats)}"))
            return
        setattr(c, stat, value)
        await target_session.save()
        self.push(A.success(f"  [ADMIN] {target_engram}.{stat} = {value}"))

    async def _do_help(self) -> None:
        lines = [
            A.separator(),
            A.header("  NEON SKIES — COMMANDS"),
            A.separator(),
            "  NAVIGATION:  N S E W U D GO <dir>  LOOK  MAP  WHO",
            "  INTERACTION: SAY <msg>  TELL <engram> <msg>  TALK <npc>  ASK <npc> ABOUT <topic>",
            "  CHARACTER:   SHEET  INVENTORY  EQUIP <item>  UNEQUIP <item>  BOOST <booster>  RECYCLE <item>",
            "  IMPLANTS:    INSTALLGRAFT <item>  REMOVEGRAFT <item>  INSTALLCYPHER <item>  REMOVECYPHER <item>",
            "               EMPFLARE  BLASTPODS  (activate biograft combat/field effects)",
            "  ECONOMY:     BUY <item>  SELL <item>  TAKE <item>  DROP <item>",
            "  SLINGS:      SLING <mind|soul|body> [description]  (freeform Sling; grafts apply by keyword)",
            "  COMBAT:      ATTACK <target>  MANEUVER <type>  HINDER <target>  SYNC <type> <target>",
            "               KNACK (spend point for +2D)  DEUSEX (re-attempt failed Sling)",
            "  OMNINET:     STARTDIVE <seed>  DIVE  BAIL  RAID <obj>  DUEL <engram>  EJECT  LEVEL",
            "               ANCHOR <diver>  PURGE <diver>  BOARD  TAKEJOB <id>",
            "  QUESTS:      JOBS  ACCEPT <quest_id>  COLLECT <quest_id>  JOURNAL",
            "  FACTIONS:    REPUTATION  (show faction standing; affects vendors and NPC dialogue)",
            "  SOCIAL:      PARTY <create|invite|accept|leave|list>",
            "  TALENTS:     MEDIC [target]  CHEMIST  ROCKER  THERAPIST [target]  TINKERER <item>",
            "  AWAKENED:    EMPATHY  KINETICISM  PRECOGNITION  SYMPATHETICISM [target]  TELEKINESIS  TRANSLOCATION",
            "  PROGRESS:    SPEND <talent>  DOWNTIME  HEAL",
            "  COMMS:       HASH <engram> <msg>  (encrypted tell)",
            "  VEHICLES:    CHASE <target>  (then FLOOR_IT / SWERVE / BRAKES / BAIL)",
            "  TUTORIAL:    TUTORIAL  TUTORIAL SKIP",
            "  ADMIN:       NPCSPAWN <id> <room>  SETSTAT <engram> <stat> <value>  (admin only)",
            "  SYSTEM:      QUIT",
            A.separator(),
        ]
        for l in lines:
            self.push(l)

    # -----------------------------------------------------------------------
    # Persistence helpers
    # -----------------------------------------------------------------------

    async def save(self) -> None:
        char = self.character
        if char:
            await db.save_character(char.engram, "", char.to_dict())

    async def _disconnect(self) -> None:
        char = self.character
        if char:
            WORLD.remove_player(char.engram, char.location)
            SESSION_MAP.pop(char.engram, None)
            WORLD.broadcast_room(char.location,
                f"  {A.player_name(char.engram)} disconnects.")
            await self.save()


# ---------------------------------------------------------------------------
# World tick
# ---------------------------------------------------------------------------

async def _world_tick(server: "MUDServer") -> None:
    from dice import d6
    tick_count = 0
    while True:
        await asyncio.sleep(config.TICK_INTERVAL)
        tick_count += 1
        try:
            # NPC ticks
            for npc in list(NPC_REGISTRY.values()):
                await npc.on_tick(WORLD)
            # Dark Horse ticks
            for ds in list(ACTIVE_DIVES.values()):
                await ds.dark_horse_tick()
            # Datastorm: every ~60 ticks (roughly 1 minute), non-Grumman Infused roll D6
            # On a 1, suffer a system shock
            if tick_count % 60 == 0:
                for engram, session in list(SESSION_MAP.items()):
                    if not session.character:
                        continue
                    c = session.character
                    if c.no_neuralnet or c.datastorm_immune:
                        continue
                    if d6() == 1:
                        st = c.add_system_shock()
                        session.push(A.warning(
                            f"  DATASTORM! A surge of corrupted signal hits your neuralnet."
                            f" System shock added: {st}."
                        ))
        except Exception:
            if config.DEBUG:
                traceback.print_exc()


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

class MUDServer:
    async def handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        addr = writer.get_extra_info("peername")
        if config.DEBUG:
            print(f"[connect] {addr}")
        session = PlayerSession(reader, writer, self)
        try:
            await session.run()
        except Exception:
            if config.DEBUG:
                traceback.print_exc()
        if config.DEBUG:
            print(f"[disconnect] {addr}")

    async def start(self) -> None:
        # Load data
        await db.connect()
        load_catalog()
        load_npcs()
        WORLD.load()
        load_quests()
        load_campaigns()
        await _seed_bulletin_board()

        server = await asyncio.start_server(
            self.handle_client,
            config.HOST,
            config.PORT,
        )
        asyncio.create_task(_world_tick(self))

        addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
        print(f"[neonskies] Listening on {addrs}")
        print(f"[neonskies] Connect with: telnet localhost {config.PORT}")

        async with server:
            await server.serve_forever()


async def _seed_bulletin_board() -> None:
    """Post starter jobs to the bulletin board if empty."""
    from quests import QUEST_REGISTRY
    # Public board (level 1)
    existing = await db.list_jobs(1)
    if not existing:
        for qid, q in QUEST_REGISTRY.items():
            if not q.broker_only:
                await db.post_job(qid, 1, {
                    "title": q.title,
                    "description": q.hook_hint,
                    "reward": q.reward_unicreds,
                    "quest_id": qid,
                })
    # Broker board (level 3 — darkNet)
    broker_existing = await db.list_jobs(3)
    if not broker_existing:
        for qid, q in QUEST_REGISTRY.items():
            if q.broker_only:
                await db.post_job(qid, 3, {
                    "title": q.title,
                    "description": q.hook_hint,
                    "reward": q.reward_unicreds,
                    "quest_id": qid,
                })


def _hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()


if __name__ == "__main__":
    try:
        asyncio.run(MUDServer().start())
    except KeyboardInterrupt:
        print("\n[neonskies] Server stopped.")
