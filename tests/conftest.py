"""Shared fixtures for Neon Skies tests."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from items import load_catalog
from world import WORLD
from npc import load_npcs
from quests import load_quests


@pytest.fixture(scope="session", autouse=True)
def load_data():
    """Load catalog, world, NPCs, quests once for the whole test session."""
    load_catalog()
    WORLD.load()
    load_npcs()
    load_quests()


@pytest.fixture
def fresh_char():
    """Return a default character with standard stats."""
    from character import Character
    return Character(
        engram="testrunner",
        mind=3, soul=3, body=3,
        cyber=3, tough=3, knack_max=3, knack=3,
    )
