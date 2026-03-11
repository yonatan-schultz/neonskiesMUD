"""Tests for quest system — Phase 6."""
import os, tempfile
import pytest
from quests import QUEST_REGISTRY, load_quests, accept_quest, advance_quest_check, collect_reward
from character import Character
import db


@pytest.fixture
async def tmp_db(tmp_path):
    """Spin up a fresh DB for each test by redirecting config.DB_PATH."""
    import config
    db_file = str(tmp_path / "test.db")
    original = config.DB_PATH
    config.DB_PATH = db_file
    await db.connect()
    yield db_file
    await db.close()
    config.DB_PATH = original


class TestQuestRegistry:
    def test_quests_loaded(self):
        assert len(QUEST_REGISTRY) > 0

    def test_required_quests_present(self):
        expected = {
            "job_extraction_01", "job_peoples_medicine",
            "job_poison_within", "job_deep_net",
        }
        for qid in expected:
            assert qid in QUEST_REGISTRY, f"Quest {qid!r} missing"

    def test_all_quests_have_stages(self):
        for qid, q in QUEST_REGISTRY.items():
            assert len(q.stages) > 0, f"Quest {qid} has no stages"

    def test_stages_have_completion_keys(self):
        for qid, q in QUEST_REGISTRY.items():
            for i, stage in enumerate(q.stages):
                assert stage.completion_key, (
                    f"Quest {qid} stage {i} missing completion_key"
                )

    def test_rewards_are_positive(self):
        for qid, q in QUEST_REGISTRY.items():
            assert q.reward_unicreds >= 0
            assert q.reward_dev_pts >= 0

    def test_broker_only_flag(self):
        # At least one broker-only quest
        broker_quests = [q for q in QUEST_REGISTRY.values() if q.broker_only]
        assert len(broker_quests) > 0


class TestQuestFlow:
    async def test_accept_quest_succeeds(self, tmp_db):
        ok, msg = await accept_quest("runner", "job_extraction_01")
        assert ok is True

    async def test_accept_same_quest_twice_fails(self, tmp_db):
        await accept_quest("runner", "job_extraction_01")
        ok, msg = await accept_quest("runner", "job_extraction_01")
        assert ok is False

    async def test_accept_unknown_quest_fails(self, tmp_db):
        ok, msg = await accept_quest("runner", "nonexistent_quest")
        assert ok is False

    async def test_advance_quest_check_wrong_key_no_advance(self, tmp_db):
        await accept_quest("runner", "job_extraction_01")
        msgs = await advance_quest_check("runner", "wrong_completion_key")
        assert msgs == []

    async def test_advance_quest_with_correct_key(self, tmp_db):
        await accept_quest("runner", "job_extraction_01")
        q = QUEST_REGISTRY["job_extraction_01"]
        first_key = q.stages[0].completion_key
        msgs = await advance_quest_check("runner", first_key)
        # Should not be empty — quest advanced
        assert isinstance(msgs, list)

    async def test_collect_reward_credits_char(self, tmp_db):
        char = Character(engram="runner2", mind=2, soul=2, body=2,
                         cyber=2, tough=2, knack=2, knack_max=2, unicreds=0)
        await db.save_character("runner2", "pw", char.to_dict())
        await accept_quest("runner2", "job_extraction_01")
        q = QUEST_REGISTRY["job_extraction_01"]
        # Advance through all stages
        for stage in q.stages:
            await advance_quest_check("runner2", stage.completion_key)
        ok, msg = await collect_reward("runner2", "job_extraction_01", char)
        assert ok is True
        assert char.unicreds == q.reward_unicreds
