import pytest

from module.conf import settings
from module.database import Database
from module.database.bangumi import build_save_path_index
from module.downloader import AddResult, DownloadClient
from module.downloader.client.mock_downloader import MockDownloader
from module.downloader.path import save_path_for
from module.manager import TorrentManager
from module.models import BangumiUpdate
from module.models.config import PluginInstance, Plugins, Slots
from test.factories import make_bangumi, make_torrent


@pytest.fixture
def downloader(monkeypatch):
    instances = [
        PluginInstance(
            id=k,
            point="downloader",
            provider="mock",
            options={"path": f"/{k}/shows", "host": f"{k}:8080"},
        )
        for k in ("a", "b")
    ]
    monkeypatch.setattr(
        settings, "plugins", Plugins(instances=instances, slots=Slots(downloader="a"))
    )
    client = DownloadClient("a").client
    assert isinstance(client, MockDownloader)
    return client


async def seed(db):
    rule = make_bangumi(
        id=1,
        save_path="/a/shows/Test Anime (2024)/Season 1",
        downloader_id="a",
        rule_name=None,
    )
    await db.bangumi.add(rule)
    return rule


def edit(rule, **changes):
    values = rule.model_dump(exclude={"id"})
    return BangumiUpdate(**{**values, **changes})


async def test_custom_folder_is_final_and_survives_other_updates(downloader):
    async with Database() as db:
        original = await seed(db)
        downloader._torrents["old"] = {
            "category": "Bangumi",
            "hash": "old",
            "save_path": original.save_path,
            "tags": "ab:1",
        }
        result = await TorrentManager(db).update_rule(
            1, edit(original, save_path="系列/Season 4")
        )
        assert result.status
        assert (
            downloader._torrents["old"]["save_path"]
            == "/a/shows/Test Anime (2024)/Season 1"
        )
    async with Database() as db:
        rule = await db.bangumi.search_id(1)
        assert rule is not None and rule.save_path == "/a/shows/系列/Season 4"
        result = await TorrentManager(db).update_rule(
            1, edit(rule, official_title="Part B", filter="480")
        )
        assert result.status
        async with DownloadClient("a") as client:
            assert (
                await client.add_torrent(
                    make_torrent(url="magnet:?xt=urn:btih:fixture"), rule
                )
                is AddResult.ADDED
            )
        added = next(v for k, v in downloader._torrents.items() if k != "old")
        assert added["save_path"] == "/a/shows/系列/Season 4"
        assert added["tags"] == "ab:1"


async def test_custom_folder_rebases_and_can_be_cleared(downloader):
    async with Database() as db:
        rule = await seed(db)
        manager = TorrentManager(db)
        assert (
            await manager.update_rule(1, edit(rule, save_path="/a/shows/Special/S4"))
        ).status
        assert save_path_for(rule, "/b/shows") == "/b/shows/Special/S4"
        assert (await manager.update_rule(1, edit(rule, downloader_id="b"))).status
        assert rule.save_path == "/b/shows/Special/S4"
        assert (await manager.update_rule(1, edit(rule, save_path="", season=4))).status
        assert rule.save_path == "/b/shows/Test Anime (2024)/Season 4"


@pytest.mark.parametrize(
    "path",
    [
        "..",
        "/a/shows",
        "../other",
        "/a/shows-old/Show",
        "/a/shows/../other",
        "D:/not-here",
        r"Series\..\private",
        "/outside/test",
        "folder\x00text",
    ],
)
async def test_rejects_paths_outside_download_area(downloader, path):
    async with Database() as db:
        rule = await seed(db)
        result = await TorrentManager(db).update_rule(1, edit(rule, save_path=path))
        assert result.status_code == 422
        assert rule.save_path == "/a/shows/Test Anime (2024)/Season 1"


async def test_shared_path_does_not_transfer_ownership(downloader):
    shared = "/a/shows/Test Anime (2024)/Season 1"
    async with Database() as db:
        first = await seed(db)
        second = make_bangumi(
            id=2,
            title_raw="Part Two",
            official_title="Part Two",
            save_path=shared,
            downloader_id="a",
        )
        assert await db.bangumi.add(second)
        assert shared not in build_save_path_index([first, second])
        for torrent_id, tags in (
            ("own", "ab:1, en"),
            ("other", "ab:2"),
            ("missing", ""),
            ("uncertain", "ab:1, ab:2"),
        ):
            downloader._torrents[torrent_id] = {
                "hash": torrent_id,
                "tags": tags,
                "save_path": shared,
                "category": "Bangumi",
            }
        response = await TorrentManager(db).delete_rule(1, file=True)
        assert response.status
        assert set(downloader._torrents) == {"other", "missing", "uncertain"}


async def test_api_changes_native_rss_path_without_relocating_downloads(
    authed_client, downloader
):
    async with Database() as db:
        rule = await seed(db)
        rule.rule_name = "existing"
        await db.bangumi.update(rule)
        fields = edit(rule, save_path="新番/Season 4").model_dump()
        downloader._torrents["old"] = {
            "hash": "old",
            "save_path": rule.save_path,
            "category": "Bangumi",
            "tags": "ab:1",
        }
    response = authed_client.patch("/api/v1/bangumi/update/1", json=fields)
    assert response.status_code == 200
    assert downloader._rules["existing"]["savePath"] == "/a/shows/新番/Season 4"
    assert (
        downloader._torrents["old"]["save_path"]
        == "/a/shows/Test Anime (2024)/Season 1"
    )
    assert (
        authed_client.get("/api/v1/bangumi/get/1").json()["save_path"]
        == "/a/shows/新番/Season 4"
    )


async def test_auto_move_only_moves_owned_tasks_in_shared_folder(downloader):
    async with Database() as db:
        rule = await seed(db)
        shared = rule.save_path
        await db.bangumi.add(
            make_bangumi(
                id=2, official_title="Other", title_raw="Other", save_path=shared
            )
        )
        for key, tags in [("ours", "ab:1"), ("theirs", "ab:2"), ("unknown", "")]:
            downloader._torrents[key] = {
                "hash": key,
                "save_path": shared,
                "category": "Bangumi",
                "tags": tags,
            }
        result = await TorrentManager(db).update_rule(1, edit(rule, season=2))
        assert result.status
        assert (
            downloader._torrents["ours"]["save_path"]
            == "/a/shows/Test Anime (2024)/Season 2"
        )
        assert downloader._torrents["theirs"]["save_path"] == shared
        assert downloader._torrents["unknown"]["save_path"] == shared
