"""Manual submission of an existing unmatched torrent (#1115)."""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx2
import pytest

from module.conf import settings
from module.database import Database
from module.downloader import AddResult, DownloadClient
from module.downloader.client.qb_downloader import QbDownloader
from module.downloader.path import manual_save_path
from module.manager.orphan import download_orphan
from module.models.config import PluginInstance, Plugins, Slots
from test.factories import make_bangumi, make_rss_item, make_torrent

URL = "/api/v1/bangumi/torrents/orphans/7/download"
DESTINATION = "/api/v1/bangumi/torrents/orphans/7/destination"
MAGNET = "magnet:?xt=urn:btih:" + "a" * 40


@pytest.fixture
def downloader(monkeypatch, mock_qb_client):
    instances = [
        PluginInstance(
            id=name,
            point="downloader",
            provider="mock",
            options={"host": f"{name}:8080", "path": f"/{name}/shows"},
        )
        for name in ("default", "feed", "rule")
    ]
    monkeypatch.setattr(
        settings,
        "plugins",
        Plugins(instances=instances, slots=Slots(downloader="default")),
    )
    with patch.object(
        DownloadClient, "_DownloadClient__getClient", return_value=mock_qb_client
    ):
        yield mock_qb_client


async def seed(*, url=MAGNET, **overrides):
    async with Database() as db:
        await db.rss.add(make_rss_item(id=3, downloader_id="feed"))
        await db.bangumi.add(make_bangumi(id=5, downloader_id="rule", season=2))
        await db.torrent.add(make_torrent(id=7, rss_id=3, url=url, **overrides))


@patch("module.security.api.DEV_AUTH_BYPASS", False)
def test_download_requires_authentication(unauthed_client):
    assert unauthed_client.get(DESTINATION).status_code == 401
    assert unauthed_client.post(URL, json={"bangumi_id": None}).status_code == 401


async def test_download_to_selected_rule(authed_client, downloader):
    await seed()
    target = authed_client.get(DESTINATION, params={"bangumi_id": 5}).json()
    assert target["path"] == "/rule/shows/Test Anime (2024)/Season 2"
    assert target["downloader_id"] == "rule"
    downloader.auth.assert_not_awaited()
    response = authed_client.post(URL, json={"bangumi_id": 5})
    assert response.status_code == 200
    downloader.add_torrents.assert_awaited_once_with(
        torrent_urls=MAGNET,
        torrent_files=None,
        save_path="/rule/shows/Test Anime (2024)/Season 2",
        category="Bangumi",
        tags="ab:5",
    )
    async with Database() as db:
        assert await db.torrent.count_orphans() == 0
        (row,) = await db.torrent.search_by_bangumi_id(5)
        assert row.id == 7 and row.downloaded and row.downloader_id == "rule"
        assert row.rss_id == 3
        rule = await db.bangumi.search_id(5)
        assert (
            rule is not None
            and rule.save_path == "/downloads/Bangumi/Test Anime (2024)/Season 1"
        )
    assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 404
    downloader.add_torrents.assert_awaited_once()


async def test_download_only_uses_feed_without_organizing(authed_client, downloader):
    await seed(url="https://example.org/episode.torrent", name="../../not-a-directory")
    with patch(
        "module.downloader.download_client.RequestContent.get_content",
        return_value=b"data",
    ) as fetch:
        response = authed_client.post(URL, json={"bangumi_id": None})
    assert response.status_code == 200
    fetch.assert_awaited_once_with("https://example.org/episode.torrent")
    downloader.add_torrents.assert_awaited_once_with(
        torrent_urls=None,
        torrent_files=b"data",
        save_path="/feed/shows/Unmatched/7",
        category="",
        tags=None,
    )
    async with Database() as db:
        (row,) = await db.torrent.search_orphans()
        assert row.downloaded and row.downloader_id == "feed"
    assert authed_client.post(URL, json={"bangumi_id": None}).status_code == 409
    downloader.add_torrents.assert_awaited_once()


async def test_reject_unknown_or_ineligible_targets(authed_client, downloader):
    assert authed_client.post(URL, json={"bangumi_id": None}).status_code == 404
    await seed()
    assert authed_client.post(URL, json={"bangumi_id": 999}).status_code == 404
    assert (
        authed_client.post(URL, json={"bangumi_id": None, "url": MAGNET}).status_code
        == 422
    )
    assert (
        authed_client.post(URL, json={"bangumi_id": 5, "folder": "alt"}).status_code
        == 422
    )
    async with Database() as db:
        assert await db.bangumi.add(
            make_bangumi(
                id=6, official_title="Disabled", title_raw="Disabled", deleted=True
            )
        )
    assert authed_client.post(URL, json={"bangumi_id": 6}).status_code == 404
    downloader.add_torrents.assert_not_awaited()


async def test_choose_folder_or_type_path_without_directory_api(
    authed_client, downloader
):
    await seed()
    preview = authed_client.get(DESTINATION).json()
    assert preview == {
        "downloader_id": "feed",
        "path": "/feed/shows",
        "folders": None,
        "can_browse": False,
    }
    downloader.auth.assert_not_awaited()
    response = authed_client.post(
        URL, json={"bangumi_id": None, "folder": "收藏/Season 2"}
    )
    assert response.status_code == 200
    assert (
        downloader.add_torrents.await_args.kwargs["save_path"]
        == "/feed/shows/收藏/Season 2"
    )


@pytest.mark.parametrize(
    "folder",
    [
        "../other",
        "/outside",
        "sub/../dir",
        "D:/elsewhere",
        r"..\folder",
        r"\\nas\area",
        "dir/.. /x",
        "bad\x00dir",
    ],
)
async def test_only_relative_subfolders(authed_client, downloader, folder):
    await seed()
    assert authed_client.get(DESTINATION, params={"folder": folder}).status_code == 422
    assert (
        authed_client.post(URL, json={"bangumi_id": None, "folder": folder}).status_code
        == 422
    )
    downloader.auth.assert_not_awaited()


def test_use_downloader_path_convention():
    assert (
        manual_save_path(r"D:\Downloads", "Show/Season 2")
        == r"D:\Downloads\Show\Season 2"
    )
    assert manual_save_path("/mnt/data", "") == "/mnt/data"


async def test_browse_qb_folders_only_below_selected_root(authed_client, monkeypatch):
    await seed()
    monkeypatch.setattr(
        settings,
        "plugins",
        Plugins(
            instances=[
                PluginInstance(
                    id="feed",
                    point="downloader",
                    provider="qbittorrent",
                    options={"path": "/shows"},
                )
            ],
            slots=Slots(downloader="feed"),
        ),
    )
    with (
        patch.object(QbDownloader, "auth", return_value=True),
        patch.object(QbDownloader, "_get") as get,
    ):
        get.return_value = httpx2.Response(
            200,
            json=[
                "/shows/A/Season 2",
                "/other/x",
                "/shows/A/Season 1",
                "/shows/A/Season 1/Extras",
            ],
        )
        result = authed_client.get(DESTINATION, params={"folder": "A"}).json()
        get.assert_awaited_once_with(
            "app/getDirectoryContent", params={"dirPath": "/shows/A", "mode": "dirs"}
        )
        assert result["folders"] == ["Season 1", "Season 2"]
        get.return_value = httpx2.Response(404)
        assert (
            authed_client.get(DESTINATION, params={"folder": ""}).json()["folders"]
            is None
        )


async def test_unconfirmed_submission_does_not_mark_downloaded(
    authed_client, downloader
):
    await seed()
    downloader.add_torrents.return_value = AddResult.FAILED
    response = authed_client.post(URL, json={"bangumi_id": 5})
    assert response.status_code == 502
    assert "核对" in response.json()["msg_zh"]
    downloader.add_torrents.assert_awaited_once()
    async with Database() as db:
        (row,) = await db.torrent.search_orphans()
        assert not row.downloaded and row.downloader_id == "default"


@pytest.mark.parametrize("rule", [None, 5])
async def test_failed_fetch_can_be_retried(authed_client, downloader, rule):
    # 种子文件未取到时可以明确知道下载器没有收到任务。
    await seed(url="https://example.org/episode.torrent")
    with patch(
        "module.downloader.download_client.RequestContent.get_content",
        side_effect=[None, b"data"],
    ):
        assert authed_client.post(URL, json={"bangumi_id": rule}).status_code == 502
        downloader.add_torrents.assert_not_awaited()
        assert authed_client.post(URL, json={"bangumi_id": rule}).status_code == 200
    downloader.add_torrents.assert_awaited_once()


async def test_retry_after_downloader_reports_failure(authed_client, downloader):
    await seed()
    with patch.object(
        DownloadClient, "add_torrent", side_effect=[AddResult.FAILED, AddResult.ADDED]
    ) as send:
        assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 502
        assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 200
        assert send.await_count == 2


async def test_duplicate_does_not_claim_ownership(authed_client, downloader):
    await seed()
    downloader.add_torrents.return_value = AddResult.DUPLICATE
    assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 200
    async with Database() as db:
        (row,) = await db.torrent.search_orphans()
        assert row.downloaded and row.downloader_id == "rule"
    assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 409
    downloader.add_torrents.assert_awaited_once()


async def test_record_replaced_during_submission_is_not_overwritten(
    authed_client, downloader
):
    await seed()

    async def replace_row(**kwargs):
        async with Database() as db:
            await db.torrent.delete_orphans()
            await db.torrent.add(
                make_torrent(id=7, url="https://example.org/other.torrent")
            )
        return AddResult.ADDED

    downloader.add_torrents.side_effect = replace_row
    assert authed_client.post(URL, json={"bangumi_id": 5}).status_code == 409
    async with Database() as db:
        (row,) = await db.torrent.search_orphans()
        assert row.url.endswith("/other.torrent") and not row.downloaded


async def test_unreachable_downloader_keeps_orphan(authed_client, downloader):
    await seed()
    downloader.auth.return_value = False
    assert authed_client.post(URL, json={"bangumi_id": None}).status_code == 503
    downloader.add_torrents.assert_not_awaited()
    async with Database() as db:
        (row,) = await db.torrent.search_orphans()
        assert not row.downloaded


async def test_concurrent_clicks_submit_once(downloader):
    await seed()
    started, resume = asyncio.Event(), asyncio.Event()

    async def submit(**kwargs):
        started.set()
        await resume.wait()
        return AddResult.ADDED

    downloader.add_torrents.side_effect = submit
    async with Database() as first, Database() as second:
        task = asyncio.create_task(download_orphan(first, 7, None))
        try:
            await asyncio.wait_for(started.wait(), timeout=3)
            other = await asyncio.wait_for(download_orphan(second, 7, 5), timeout=3)
            assert other.status_code == 409
        finally:
            resume.set()
            await task
    downloader.add_torrents.assert_awaited_once()
