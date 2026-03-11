"""Tests for Phase 8: World Content expansion."""
import json
import os
import pytest
from unittest.mock import MagicMock, patch


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


# ---------------------------------------------------------------------------
# Room graph
# ---------------------------------------------------------------------------

class TestRoomExpansion:
    def _load_rooms(self):
        with open(os.path.join(DATA_DIR, "rooms.json")) as f:
            return {r["id"]: r for r in json.load(f)}

    def test_room_count_at_least_48(self):
        rooms = self._load_rooms()
        assert len(rooms) >= 48

    def test_all_exits_have_reverse(self):
        """Every exit destination should exist as a room."""
        rooms = self._load_rooms()
        missing = []
        for rid, room in rooms.items():
            for direction, dest in room.get("exits", {}).items():
                if dest not in rooms:
                    missing.append((rid, direction, dest))
        assert missing == [], f"Exits pointing to non-existent rooms: {missing}"

    def test_arcadia_server_hardened_node(self):
        rooms = self._load_rooms()
        assert "arcadia_server" in rooms
        assert rooms["arcadia_server"].get("hardened_node") is True

    def test_new_horizon_gate_exists(self):
        rooms = self._load_rooms()
        assert "new_horizon_gate" in rooms

    def test_terryton_blitzer_hq_exists(self):
        rooms = self._load_rooms()
        assert "terryton_blitzer_hq" in rooms

    def test_downtown_newsroom_exists(self):
        rooms = self._load_rooms()
        assert "downtown_newsroom" in rooms

    def test_earthward_hub_has_west_exit(self):
        """Hub should now connect west to the new lounge."""
        rooms = self._load_rooms()
        hub = rooms["earthward_hub"]
        assert "west" in hub["exits"]
        assert hub["exits"]["west"] == "earthward_lounge"

    def test_arcadia_corporate_connects_to_server(self):
        rooms = self._load_rooms()
        corp = rooms["arcadia_corporate"]
        assert corp["exits"].get("north") == "arcadia_server"

    def test_new_districts_present(self):
        rooms = self._load_rooms()
        districts = {r["district"] for r in rooms.values()}
        for d in ("Earthward", "Terryton", "Downtown", "Delmont", "Arcadia", "New Horizon"):
            assert d in districts


# ---------------------------------------------------------------------------
# NPC expansion
# ---------------------------------------------------------------------------

class TestNPCExpansion:
    def _load_npcs(self):
        with open(os.path.join(DATA_DIR, "npcs.json")) as f:
            return {n["id"]: n for n in json.load(f)}

    def test_npc_count_at_least_35(self):
        npcs = self._load_npcs()
        assert len(npcs) >= 35

    def test_blitzer_captain_is_llm(self):
        npcs = self._load_npcs()
        assert "blitzer_captain" in npcs
        assert npcs["blitzer_captain"]["npc_type"] == "llm"

    def test_news_editor_in_newsroom(self):
        npcs = self._load_npcs()
        assert "news_editor" in npcs
        assert npcs["news_editor"]["home_room"] == "downtown_newsroom"

    def test_corp_exec_in_arcadia(self):
        npcs = self._load_npcs()
        assert "corp_exec" in npcs
        assert "arcadia" in npcs["corp_exec"]["home_room"]

    def test_lab_scientist_in_nh_lab(self):
        npcs = self._load_npcs()
        assert "lab_scientist" in npcs
        assert npcs["lab_scientist"]["home_room"] == "new_horizon_lab"

    def test_informant_rhen_in_terryton_residential(self):
        npcs = self._load_npcs()
        assert "informant_rhen" in npcs
        assert npcs["informant_rhen"]["home_room"] == "terryton_residential"

    def test_blitzer_scout_is_hostile(self):
        npcs = self._load_npcs()
        assert "blitzer_scout" in npcs
        assert npcs["blitzer_scout"].get("is_hostile") is True

    def test_all_npc_home_rooms_exist(self):
        npcs = self._load_npcs()
        with open(os.path.join(DATA_DIR, "rooms.json")) as f:
            room_ids = {r["id"] for r in json.load(f)}
        missing = [
            npc_id for npc_id, npc in npcs.items()
            if npc.get("home_room") and npc["home_room"] not in room_ids
        ]
        assert missing == [], f"NPCs with invalid home rooms: {missing}"


# ---------------------------------------------------------------------------
# Quest expansion
# ---------------------------------------------------------------------------

class TestQuestExpansion:
    def _load_quests(self):
        with open(os.path.join(DATA_DIR, "quests.json")) as f:
            return {q["id"]: q for q in json.load(f)}

    def test_open_season_quest_exists(self):
        quests = self._load_quests()
        assert "job_open_season" in quests

    def test_dark_signal_quest_exists(self):
        quests = self._load_quests()
        assert "job_dark_signal" in quests

    def test_open_season_has_subdue_stage(self):
        quests = self._load_quests()
        q = quests["job_open_season"]
        keys = [s["completion_key"] for s in q["stages"]]
        assert "subdue_informant_rhen" in keys

    def test_dark_signal_has_interface_and_raid_stages(self):
        quests = self._load_quests()
        q = quests["job_dark_signal"]
        keys = [s["completion_key"] for s in q["stages"]]
        assert "interface_arcadia_server" in keys
        assert "raid_4_dark_signal" in keys

    def test_open_season_giver_is_blitzer_captain(self):
        quests = self._load_quests()
        q = quests["job_open_season"]
        assert q["giver_npc_id"] == "blitzer_captain"

    def test_dark_signal_giver_is_news_editor(self):
        quests = self._load_quests()
        q = quests["job_dark_signal"]
        assert q["giver_npc_id"] == "news_editor"

    def test_quest_count_at_least_8(self):
        quests = self._load_quests()
        assert len(quests) >= 8


# ---------------------------------------------------------------------------
# SecNet news
# ---------------------------------------------------------------------------

class TestSecnetNews:
    def _load_news(self):
        with open(os.path.join(DATA_DIR, "secnet_news.json")) as f:
            return json.load(f)

    def test_news_file_exists(self):
        path = os.path.join(DATA_DIR, "secnet_news.json")
        assert os.path.exists(path)

    def test_at_least_10_news_items(self):
        news = self._load_news()
        assert len(news) >= 10

    def test_each_item_has_headline_and_body(self):
        for item in self._load_news():
            assert "headline" in item
            assert "body" in item
            assert len(item["headline"]) > 5
            assert len(item["body"]) > 10

    def test_awakened_sighting_item_present(self):
        news = self._load_news()
        ids = {n["id"] for n in news}
        assert "sn_awakened_sighting" in ids


# ---------------------------------------------------------------------------
# World.py hardened_node
# ---------------------------------------------------------------------------

class TestHardenedNode:
    def test_room_dataclass_has_hardened_node(self):
        from world import Room
        r = Room(id="x", name="x", description="x")
        assert hasattr(r, "hardened_node")
        assert r.hardened_node is False

    def test_world_loads_hardened_node_from_json(self):
        from world import World
        w = World()
        w.load()
        room = w.get_room("arcadia_server")
        assert room is not None
        assert room.hardened_node is True

    def test_normal_rooms_not_hardened(self):
        from world import World
        w = World()
        w.load()
        room = w.get_room("earthward_hub")
        assert room.hardened_node is False


# ---------------------------------------------------------------------------
# NPC civilian flee
# ---------------------------------------------------------------------------

class TestCivilianFlee:
    async def test_civilian_flees_when_combat_active(self):
        from npc import NPC, NPC_REGISTRY
        from world import World, Room
        import combat as combat_mod

        w = World()
        r1 = Room(id="room_a", name="A", description="A", exits={"north": "room_b"})
        r2 = Room(id="room_b", name="B", description="B", exits={"south": "room_a"})
        w.rooms["room_a"] = r1
        w.rooms["room_b"] = r2

        civ = NPC(id="test_civ", name="TestCiv", role="civilian", home_room="room_a")
        civ.current_room = "room_a"

        # Simulate active combat in room_a
        fake_combat = MagicMock()
        combat_mod.ACTIVE_COMBATS["room_a"] = fake_combat
        try:
            await civ.on_tick(w)
            assert civ.current_room == "room_b"
        finally:
            combat_mod.ACTIVE_COMBATS.pop("room_a", None)

    async def test_civilian_does_not_flee_without_combat(self):
        from npc import NPC
        from world import World, Room

        w = World()
        r1 = Room(id="room_c", name="C", description="C", exits={"north": "room_d"})
        r2 = Room(id="room_d", name="D", description="D", exits={"south": "room_c"})
        w.rooms["room_c"] = r1
        w.rooms["room_d"] = r2

        civ = NPC(id="test_civ2", name="TestCiv2", role="civilian", home_room="room_c")
        civ.current_room = "room_c"

        await civ.on_tick(w)
        assert civ.current_room == "room_c"
