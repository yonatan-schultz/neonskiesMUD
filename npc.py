"""NPC base classes — Bot (rule-driven) and LLMNpc (Claude-powered)."""

from __future__ import annotations
import json, os, asyncio, random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

import db
import llm as llm_mod

if TYPE_CHECKING:
    from server import PlayerSession
    from character import Character


# ---------------------------------------------------------------------------
# Registry — populated by load_npcs()
# ---------------------------------------------------------------------------
NPC_REGISTRY: dict[str, "NPC"] = {}


# ---------------------------------------------------------------------------
# Base NPC
# ---------------------------------------------------------------------------

@dataclass
class NPC:
    id: str
    name: str
    role: str           # contact | broker | vendor | hostile | patcher | civilian | guard
    description: str    = ""
    persona: str        = ""    # LLM system-prompt persona
    home_room: str      = ""
    current_room: str   = ""
    patrol_path: list   = field(default_factory=list)
    patrol_idx: int     = 0

    # Combat stats
    body: int = 2
    mind: int = 2
    soul: int = 2
    cyber: int = 1
    tough: int = 2
    knack: int = 2
    wounds: int = 0
    is_subdued: bool = False
    is_hostile: bool = False
    faction: str = ""

    # Vendor / patcher
    sells: list = field(default_factory=list)   # list of item_ids

    # Quest
    quest_ids: list = field(default_factory=list)

    # Loot (dropped on defeat)
    loot_ids: list = field(default_factory=list)

    def is_alive(self) -> bool:
        return not self.is_subdued

    def take_wound(self, n: int) -> int:
        taken = min(n, self.tough - self.wounds)
        self.wounds += taken
        if self.wounds >= self.tough:
            self.is_subdued = True
        return taken

    async def on_tick(self, world: "World") -> None:  # noqa: F821
        """Called each world tick. Override in subclasses."""
        # Civilian flee: move away if combat is active in current room
        if self.role == "civilian":
            from combat import ACTIVE_COMBATS
            if self.current_room in ACTIVE_COMBATS:
                room = world.get_room(self.current_room)
                if room and room.exits:
                    escape_dir = next(iter(room.exits.values()))
                    escape_room = world.get_room(escape_dir)
                    if escape_room:
                        world.broadcast_room(self.current_room,
                            f"  {self.name} panics and flees!")
                        self.current_room = escape_dir
                return

        # RCPD reinforcement: spawn extra officer after round 2 of combat
        if self.role == "guard" and self.faction == "rcpd":
            from combat import ACTIVE_COMBATS, Combatant, start_combat
            combat = ACTIVE_COMBATS.get(self.current_room)
            if combat and combat.round >= 2:
                already_reinforced = any(
                    c.engram == "rcpd_reinforcement" for c in combat.combatants
                )
                if not already_reinforced:
                    reinforcement = NPC(
                        id="rcpd_reinforcement",
                        name="RCPD Backup",
                        role="guard",
                        faction="rcpd",
                        is_hostile=False,
                        body=3, mind=2, soul=2, cyber=3, tough=3, knack=2,
                    )
                    reinforcement.current_room = self.current_room
                    NPC_REGISTRY["rcpd_reinforcement"] = reinforcement
                    c = Combatant(
                        engram="rcpd_reinforcement",
                        is_player=False,
                        npc=reinforcement,
                    )
                    combat.add_combatant(c)
                    world.broadcast_room(self.current_room,
                        "  RCPD backup arrives! An additional officer joins the fight.")

        if self.patrol_path and len(self.patrol_path) > 1:
            self.patrol_idx = (self.patrol_idx + 1) % len(self.patrol_path)
            next_room = self.patrol_path[self.patrol_idx]
            if next_room != self.current_room:
                old_room = world.get_room(self.current_room)
                new_room = world.get_room(next_room)
                if old_room and new_room:
                    world.broadcast_room(self.current_room,
                        f"  {self.name} slips away into the shadows.")
                    self.current_room = next_room
                    world.broadcast_room(self.current_room,
                        f"  {self.name} arrives.")

    def short_desc(self) -> str:
        return self.description or f"A {self.role}."

    async def handle_talk(
        self, session: "PlayerSession", message: str
    ) -> str:
        """Default: canned response. LLMNpc overrides this."""
        return f'{self.name} says, "Not much to say, nocturner."'

    async def handle_buy(self, session: "PlayerSession", item_name: str) -> str:
        if not self.sells:
            return f"{self.name} has nothing to sell."
        char = session.character
        # Faction rep gate: rep <= -2 → vendor refuses
        if self.faction and char.get_rep(self.faction) <= -2:
            label = char.REP_LABELS.get(char.get_rep(self.faction), "Unfriendly")
            return f'{self.name} eyes you coldly. "Take your credits elsewhere. You\'re not welcome here." [{self.faction.capitalize()} rep: {label}]'
        import items as items_mod
        item = next(
            (items_mod.clone(iid) for iid in self.sells
             if (items_mod.get(iid) and items_mod.get(iid).name.lower().startswith(item_name.lower()))),
            None,
        )
        if item is None:
            return f"{self.name} doesn't carry that."
        if char.unicreds < item.value:
            return f"You need U{item.value}. You have U{char.unicreds}."
        char.unicreds -= item.value
        char.add_item(item)
        await session.save()
        return f"You buy {item.name} for U{item.value}. Remaining: U{char.unicreds}."

    async def handle_heal(self, session: "PlayerSession") -> str:
        if self.role != "patcher":
            return f"{self.name} doesn't patch bodies."
        char = session.character
        cost_per = 100
        healed = 0
        burned = 0
        total_cost = 0
        while char.wounds > 0 and char.unicreds >= cost_per:
            char.unicreds -= cost_per
            char.heal_wound(1)
            total_cost += cost_per
            healed += 1
        while char.burn > 0 and char.unicreds >= cost_per:
            char.unicreds -= cost_per
            char.heal_burn(1)
            total_cost += cost_per
            burned += 1
        await session.save()
        return (f"{self.name} patches you up. Healed {healed} wound(s), "
                f"cleared {burned} burn. Cost: U{total_cost}. "
                f"Remaining: U{char.unicreds}.")


# ---------------------------------------------------------------------------
# LLM-powered NPC
# ---------------------------------------------------------------------------

class LLMNpc(NPC):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    async def handle_talk(self, session: "PlayerSession", message: str) -> str:
        engram = session.character.engram
        history, reputation = await db.get_npc_memory(self.id, engram)

        # Build quest hook hints
        quest_hooks = ""
        if self.quest_ids:
            active = await db.list_active_quests(engram)
            active_ids = {q["quest_id"] for q in active}
            available = [qid for qid in self.quest_ids if qid not in active_ids]
            if available:
                from quests import QUEST_REGISTRY
                hints = []
                for qid in available[:2]:
                    q = QUEST_REGISTRY.get(qid)
                    if q:
                        hints.append(q.hook_hint)
                quest_hooks = " | ".join(hints)

        world_context = self._world_context(session)

        reply = await llm_mod.npc_reply(
            npc_persona=self.persona,
            npc_name=self.name,
            player_engram=engram,
            player_message=message,
            history=history,
            reputation=reputation,
            world_context=world_context,
            quest_hooks=quest_hooks,
        )

        # Update memory
        history.append({"role": "user", "content": message})
        history.append({"role": "assistant", "content": reply})
        if len(history) > 40:
            # Summarise old portion
            history = history[-20:]
        await db.save_npc_memory(self.id, engram, history, reputation)

        return f'{self.name} says, "{reply}"'

    def _world_context(self, session: "PlayerSession") -> str:
        from world import WORLD
        room = WORLD.get_room(self.current_room)
        room_name = room.name if room else self.current_room
        return (f"Location: {room_name} ({room.district if room else ''}). "
                f"Player has U{session.character.unicreds} unicreds. "
                f"Player wounds: {session.character.wounds}/{session.character.tough}.")


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------

def load_npcs(path: str | None = None) -> None:
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "data", "npcs.json")
    with open(path) as f:
        data = json.load(f)
    for d in data:
        npc_type = d.pop("npc_type", "bot")
        if npc_type == "llm":
            npc = LLMNpc(**d)
        else:
            npc = NPC(**d)
        npc.current_room = npc.home_room
        NPC_REGISTRY[npc.id] = npc


def get_npc(npc_id: str) -> Optional[NPC]:
    return NPC_REGISTRY.get(npc_id)


def npcs_in_room(room_id: str) -> list[NPC]:
    return [n for n in NPC_REGISTRY.values() if n.current_room == room_id]


def find_npc_by_name(name: str, room_id: str) -> Optional[NPC]:
    name_lower = name.lower()
    for npc in NPC_REGISTRY.values():
        if npc.current_room == room_id and npc.name.lower().startswith(name_lower):
            return npc
    return None
