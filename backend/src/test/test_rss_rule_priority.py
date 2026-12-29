import xml.etree.ElementTree as ET
from unittest.mock import AsyncMock, patch

import pytest

from module.conf import settings
from module.database import Database
from module.downloader import AddResult
from module.models import ResponseModel
from module.network import RequestContent
from module.rss import RSSAnalyser, RSSEngine
from module.searcher import SearchTorrent
from test.factories import SingleClientPool, make_bangumi, make_rss_item


def feed_xml(*titles):
    root = ET.Element("rss")
    channel = ET.SubElement(root, "channel")
    for i, title in enumerate(titles):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "link").text = f"https://example.org/{i}.torrent"
    return root


LOW = "[Sub] Sample Show - 01 [720p].mkv"
HIGH = "[Sub] Sample Show - 01 [1080p].mkv"
OTHER = "[Sub] Other Show - 01 [720p].mkv"


@pytest.fixture(autouse=True)
def global_exclusions(monkeypatch):
    monkeypatch.setattr(settings.rss_parser, "filter", ["720"])


@pytest.mark.parametrize("aggregate", [True, False])
@pytest.mark.parametrize("engine_name", ["classic", "tokenizer"])
async def test_matched_rule_can_allow_global_exclusion(
    db_engine, aggregate, engine_name, monkeypatch
):
    monkeypatch.setattr(settings.rss_parser, "engine", engine_name)
    async with Database(engine=db_engine) as db:
        engine = RSSEngine(db)
        await db.rss.add(make_rss_item(aggregate=aggregate))
        rule = make_bangumi(title_raw="Sample Show", filter="1080")
        await db.bangumi.add(rule)
        client = AsyncMock()
        client.add_torrent.return_value = AddResult.ADDED
        analyser = RSSAnalyser()
        with (
            patch.object(
                RequestContent, "get_xml", return_value=feed_xml(LOW, HIGH, OTHER)
            ) as request,
            patch.object(
                analyser, "torrents_to_data", return_value=([], [])
            ) as discover,
        ):
            await engine.refresh_rss(SingleClientPool(client), analyser=analyser)
            await engine.refresh_rss(SingleClientPool(client), analyser=analyser)
        assert request.await_count == 2
        discover.assert_not_awaited()
        client.add_torrent.assert_awaited_once()
        torrent, matched = client.add_torrent.await_args.args
        assert torrent.name == LOW and matched.id == rule.id
        records = await db.torrent.search_all()
        assert {r.name for r in records if r.downloaded} == {LOW}
        assert OTHER not in {r.name for r in records}


@pytest.mark.parametrize(
    ("terms", "disabled", "expected"),
    [
        ("720", False, False),
        ("720,1080", False, False),
        ("", False, True),
        ("1080", True, False),
    ],
)
async def test_only_enabled_rules_override_global(db_engine, terms, disabled, expected):
    async with Database(engine=db_engine) as db:
        await db.rss.add(make_rss_item(aggregate=False))
        await db.bangumi.add(
            make_bangumi(title_raw="Sample Show", filter=terms, deleted=disabled)
        )
        client = AsyncMock()
        client.add_torrent.return_value = AddResult.ADDED
        with patch.object(RequestContent, "get_xml", return_value=feed_xml(LOW)):
            await RSSEngine(db).refresh_rss(SingleClientPool(client))
        assert client.add_torrent.await_count == int(expected)
        assert len(await db.torrent.search_all()) == int(expected)


async def test_existing_rule_does_not_bypass_plugin_filter(db_engine):
    async with Database(engine=db_engine) as db:
        await db.rss.add(make_rss_item(aggregate=False))
        await db.bangumi.add(make_bangumi(title_raw="Sample Show", filter="1080"))
        client = AsyncMock()
        with (
            patch.object(RequestContent, "get_xml", return_value=feed_xml(LOW)),
            patch("module.rss.engine.plugin_host.hook_runner", return_value=object()),
            patch.object(RSSEngine, "plugin_accepts", return_value=False) as accept,
        ):
            await RSSEngine(db).refresh_rss(SingleClientPool(client))
        accept.assert_awaited_once()
        client.add_torrent.assert_not_awaited()


async def test_preview_and_discovery_keep_global_exclusions(db_engine):
    analyser = RSSAnalyser()
    item = make_rss_item(aggregate=True)
    async with Database(engine=db_engine) as db:
        await db.rss.add(item)
        with (
            patch.object(RequestContent, "get_xml", return_value=feed_xml("", LOW)),
            patch.object(
                analyser, "torrents_to_data", return_value=([], [])
            ) as discover,
        ):
            preview = await analyser.link_to_data(item)
            await RSSEngine(db).refresh_rss(
                SingleClientPool(AsyncMock()), analyser=analyser
            )
        assert isinstance(preview, ResponseModel) and preview.status_code == 406
        discover.assert_not_awaited()
        assert await db.torrent.search_all() == []


async def test_season_search_uses_rule_but_normal_search_keeps_global():
    search = SearchTorrent()
    item = make_rss_item()
    rule = make_bangumi(title_raw="Sample Show", filter="1080")
    with (
        patch.object(
            RequestContent, "get_xml", return_value=feed_xml(LOW, HIGH, OTHER)
        ),
        patch.object(search, "special_url", return_value=item),
    ):
        assert [t.name for t in await search.search_torrents(item)] == [HIGH]
        assert [t.name for t in await search.search_season(rule)] == [LOW]
