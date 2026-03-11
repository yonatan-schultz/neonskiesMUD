"""Tests for world graph — Phase 1."""
import pytest
from world import WORLD


class TestRoomLoading:
    def test_rooms_loaded(self):
        assert len(WORLD.rooms) > 0

    def test_earthward_hub_exists(self):
        room = WORLD.get_room("earthward_hub")
        assert room is not None
        assert room.name

    def test_all_rooms_have_exits_or_are_dead_ends(self):
        for room_id, room in WORLD.rooms.items():
            assert isinstance(room.exits, dict), f"{room_id} exits not a dict"

    def test_all_exit_targets_exist(self):
        for room_id, room in WORLD.rooms.items():
            for direction, dest in room.exits.items():
                assert dest in WORLD.rooms, (
                    f"Room {room_id} exit '{direction}' points to unknown room {dest!r}"
                )

    def test_rooms_have_names_and_descriptions(self):
        for room_id, room in WORLD.rooms.items():
            assert room.name, f"{room_id} has no name"
            assert room.description, f"{room_id} has no description"

    def test_districts_assigned(self):
        districts = {r.district for r in WORLD.rooms.values()}
        assert len(districts) > 1


class TestMovement:
    def test_valid_move_returns_new_room(self):
        room = WORLD.get_room("earthward_hub")
        for direction, dest_id in room.exits.items():
            result = WORLD.move("earthward_hub", direction)
            assert result == dest_id
            break  # just test one exit

    def test_invalid_direction_returns_none(self):
        result = WORLD.move("earthward_hub", "zorkward")
        assert result is None

    def test_invalid_room_returns_none(self):
        result = WORLD.move("no_such_room", "north")
        assert result is None

    def test_all_directions_lowercase(self):
        for room_id, room in WORLD.rooms.items():
            for direction in room.exits:
                assert direction == direction.lower(), (
                    f"Exit direction {direction!r} in {room_id} is not lowercase"
                )


class TestPlayerTracking:
    def test_add_player_to_room(self):
        room = WORLD.get_room("earthward_hub")
        room.players.discard("test_player")
        WORLD.add_player("test_player", "earthward_hub")
        assert "test_player" in room.players

    def test_remove_player_from_room(self):
        WORLD.add_player("test_player2", "earthward_hub")
        WORLD.remove_player("test_player2", "earthward_hub")
        room = WORLD.get_room("earthward_hub")
        assert "test_player2" not in room.players

    def test_remove_nonexistent_player_is_safe(self):
        WORLD.remove_player("ghost_player", "earthward_hub")  # Should not raise


class TestRoomFlags:
    def test_omni_nodes_exist(self):
        omni_rooms = [r for r in WORLD.rooms.values() if r.omni_node]
        assert len(omni_rooms) > 0

    def test_scrambler_rooms_exist(self):
        scrambler_rooms = [r for r in WORLD.rooms.values() if r.scrambler]
        assert len(scrambler_rooms) > 0
