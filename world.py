"""Room graph and world state."""

from __future__ import annotations
import json, os
from dataclasses import dataclass, field
from typing import Optional


DIRECTIONS = {
    "n": "north", "s": "south", "e": "east", "w": "west",
    "u": "up",    "d": "down",  "north": "north", "south": "south",
    "east": "east", "west": "west", "up": "up", "down": "down",
    "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest",
    "northeast": "northeast", "northwest": "northwest",
    "southeast": "southeast", "southwest": "southwest",
}

DIR_ABBREV = {v: k for k, v in DIRECTIONS.items() if len(k) <= 2 and k != v}


@dataclass
class Room:
    id: str
    name: str
    description: str
    district: str = "Unknown"
    exits: dict = field(default_factory=dict)   # direction -> room_id
    omni_node: bool = True     # can a dive be initiated?
    scrambler: bool = False    # cybercafe — hazard re-roll
    hardened_node: bool = False  # Interface syncs capped at 4D, no Deus Ex
    item_ids: list = field(default_factory=list)  # static items present
    npc_ids: list = field(default_factory=list)   # NPCs that spawn here

    # Runtime state (not persisted in rooms.json)
    players: set = field(default_factory=set)     # engrams of players present
    dropped_items: list = field(default_factory=list)

    def exit_list(self) -> str:
        if not self.exits:
            return "none"
        return "  ".join(
            f"[{DIR_ABBREV.get(d, d)}]{d}" for d in sorted(self.exits)
        )

    def to_look(self, viewer_engram: str = "") -> list[str]:
        from ansi import room_name, room_desc, exits_line, npc_name, player_name, separator
        lines = [
            separator(),
            room_name(f"  {self.name}"),
            room_desc(f"  {self.district}"),
            separator(),
            room_desc(self.description),
            "",
            exits_line(f"  Exits: {self.exit_list()}"),
        ]
        # NPCs
        from npc import NPC_REGISTRY
        for nid in self.npc_ids:
            npc = NPC_REGISTRY.get(nid)
            if npc and npc.current_room == self.id:
                lines.append(f"  {npc_name(npc.name)} is here.")
        # Other players
        for eng in self.players:
            if eng != viewer_engram:
                lines.append(f"  {player_name(eng)} is here.")
        return lines


class World:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def load(self, path: str | None = None) -> None:
        if path is None:
            path = os.path.join(os.path.dirname(__file__), "data", "rooms.json")
        with open(path) as f:
            data = json.load(f)
        for rd in data:
            # Don't pass runtime fields to constructor
            room = Room(
                id=rd["id"],
                name=rd["name"],
                description=rd["description"],
                district=rd.get("district", "Unknown"),
                exits=rd.get("exits", {}),
                omni_node=rd.get("omni_node", True),
                scrambler=rd.get("scrambler", False),
                hardened_node=rd.get("hardened_node", False),
                item_ids=rd.get("item_ids", []),
                npc_ids=rd.get("npc_ids", []),
            )
            self.rooms[room.id] = room

    def get_room(self, room_id: str) -> Optional[Room]:
        return self.rooms.get(room_id)

    def move(self, from_id: str, direction: str) -> Optional[str]:
        """Return destination room_id, or None if no exit."""
        norm = DIRECTIONS.get(direction.lower())
        if norm is None:
            return None
        room = self.rooms.get(from_id)
        if room is None:
            return None
        return room.exits.get(norm)

    def add_player(self, engram: str, room_id: str) -> None:
        room = self.rooms.get(room_id)
        if room:
            room.players.add(engram)

    def remove_player(self, engram: str, room_id: str) -> None:
        room = self.rooms.get(room_id)
        if room:
            room.players.discard(engram)

    def broadcast_room(self, room_id: str, message: str, exclude: str = "") -> None:
        """Send message to all players in a room (non-awaitable — pushes to their queues)."""
        room = self.rooms.get(room_id)
        if not room:
            return
        from server import SESSION_MAP
        for eng in list(room.players):
            if eng == exclude:
                continue
            session = SESSION_MAP.get(eng)
            if session:
                session.push(message)


# Global singleton
WORLD = World()
