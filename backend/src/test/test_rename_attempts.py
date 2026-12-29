from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pydantic import ValidationError

from module.conf import settings
from module.database import Database
from module.downloader import DownloadClient, RenameOutcome, RenameResult
from module.manager.rename_attempts import RenameAttempts, reset_rename_attempts
from module.manager.renamer import Renamer
from module.models import EpisodeFile
from module.models.config import BangumiManage


@pytest.fixture
def client(monkeypatch, mock_qb_client):
    monkeypatch.setattr(settings.bangumi_manage, "max_rename_attempts", 2)
    monkeypatch.setattr(settings.bangumi_manage, "remove_bad_torrent", False)
    monkeypatch.setattr(settings.plugins.slots, "rename_strategy", "pn")
    mock_qb_client.torrents_info.return_value = [
        {
            "hash": "foo",
            "name": "Sample - 01",
            "save_path": "/shows/Sample/Season 1",
            "tags": "",
            "added_on": 1,
        }
    ]
    mock_qb_client.torrents_files.return_value = [{"name": "bad.mkv", "size": 1}]
    with patch.object(
        DownloadClient, "_DownloadClient__getClient", return_value=mock_qb_client
    ):
        yield DownloadClient()


@pytest.fixture(autouse=True)
def reset_counts():

    reset_rename_attempts()
    yield
    reset_rename_attempts()


async def tick(client, parser):
    renamer = Renamer(client)
    with (
        patch.object(renamer._parser, "torrent_parser", parser),
        patch.object(
            renamer,
            "_batch_lookup_offsets",
            AsyncMock(return_value={"foo": (0, "episode")}),
        ),
    ):
        return await renamer.rename()


def test_limit_default_and_validation():
    assert BangumiManage().max_rename_attempts == 0
    with pytest.raises(ValidationError):
        BangumiManage(max_rename_attempts=-1)


@pytest.mark.parametrize("collection", [False, True])
async def test_limits_failure_rounds_without_deleting_or_marking_done(
    client, mock_qb_client, collection, caplog
):

    if collection:
        mock_qb_client.torrents_files.return_value.append(
            {"name": "second.mkv", "size": 2}
        )
    parser = Mock(return_value=None)
    for _ in range(5):
        await tick(client, parser)
    assert parser.call_count == (4 if collection else 2)
    assert mock_qb_client.torrents_files.await_count == 2
    mock_qb_client.add_tag.assert_not_awaited()
    mock_qb_client.torrents_delete.assert_not_awaited()
    mock_qb_client.set_category.assert_not_awaited()
    assert sum("rename attempt limit" in msg for msg in caplog.messages) == 1


async def test_zero_preserves_unlimited_retries(client, monkeypatch):

    monkeypatch.setattr(settings.bangumi_manage, "max_rename_attempts", 0)
    parser = Mock(return_value=None)
    for _ in range(4):
        await tick(client, parser)
    assert parser.call_count == 4


async def test_reset_removed_changed_and_other_instance(
    client, mock_qb_client, monkeypatch
):

    monkeypatch.setattr(settings.bangumi_manage, "max_rename_attempts", 1)
    parser = Mock(return_value=None)
    await tick(client, parser)
    await tick(client, parser)
    assert parser.call_count == 1
    original = client.instance_id
    client.instance_id = "second"
    await tick(client, parser)
    client.instance_id = original
    await tick(client, parser)
    assert parser.call_count == 2
    item = mock_qb_client.torrents_info.return_value[0]
    item["added_on"] = 2
    await tick(client, parser)
    assert parser.call_count == 3
    mock_qb_client.torrents_info.return_value = []
    await tick(client, parser)
    mock_qb_client.torrents_info.return_value = [item]
    await tick(client, parser)
    assert parser.call_count == 4
    reset_rename_attempts()
    await tick(client, parser)
    assert parser.call_count == 5


async def test_cooldown_does_not_spend_an_attempt(client, mock_qb_client):

    parser = Mock(
        return_value=EpisodeFile(
            media_path="bad.mkv", title="Sample", season=1, episode=1, suffix=".mkv"
        )
    )
    mock_qb_client.torrents_rename_file.return_value = RenameResult(
        RenameOutcome.RETRYABLE_FAILURE
    )
    await tick(client, parser)
    await tick(client, parser)
    await tick(client, parser)
    assert mock_qb_client.torrents_rename_file.await_count == 1
    async with Database() as db:
        row = await db.rename_operation.get_by_target(
            downloader_type=Renamer(client)._downloader_type(),
            save_path="/shows/Sample/Season 1",
            target_path="Sample S01E01.mkv",
        )
        assert row is not None and row.state == "retry"
        await db.rename_operation.set_state(
            row.id, "retry", retry_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    await tick(client, parser)
    assert mock_qb_client.torrents_rename_file.await_count == 2
    before = parser.call_count
    await tick(client, parser)
    assert parser.call_count == before


def test_success_resets_budget_and_active_replacements_are_never_limited(monkeypatch):
    monkeypatch.setattr(settings.bangumi_manage, "max_rename_attempts", 2)
    tasks = [{"hash": "a", "name": "first"}, {"hash": "b", "name": "second"}]
    offsets = {"a": (0, "episode"), "b": (0, "episode")}
    attempts = RenameAttempts("main")
    assert attempts.select(tasks, set(), offsets) == tasks
    attempts.failed("a")
    attempts.failed("b")
    assert attempts.select(tasks, set(), offsets) == tasks
    attempts.succeeded("a")
    attempts.failed("b")
    assert attempts.select(tasks, set(), offsets) == tasks[:1]
    attempts.failed("a")
    assert attempts.select(tasks, {"b"}, offsets) == tasks
    attempts.failed("a")
    attempts.failed("b")
    assert attempts.select(tasks, {"b"}, offsets) == tasks[1:]
    offsets["a"] = (12, "episode")
    assert attempts.select(tasks, set(), offsets) == tasks
