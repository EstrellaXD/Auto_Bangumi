from module.database import Database
from test.factories import make_rss_item, make_torrent


async def test_edit_feed_keeps_history_and_resets_stale_status(authed_client):
    async with Database() as db:
        await db.rss.add(
            make_rss_item(
                id=4,
                enabled=False,
                connection_status="error",
                last_checked_at="yesterday",
                last_error="offline",
            )
        )
        await db.torrent.add(make_torrent(rss_id=4))
    endpoint = "/api/v1/rss/update/4"
    assert authed_client.patch(endpoint, json={"name": "Renamed"}).status_code == 200
    async with Database() as db:
        feed = await db.rss.search_id(4)
        assert feed is not None and feed.last_error == "offline"
    assert (
        authed_client.patch(
            endpoint, json={"url": "https://new.example/feed"}
        ).status_code
        == 200
    )
    async with Database() as db:
        feed = await db.rss.search_id(4)
        assert feed is not None and feed.name == "Renamed" and not feed.enabled
        assert feed.url == "https://new.example/feed"
        assert feed.connection_status is feed.last_error is feed.last_checked_at is None
        assert len(await db.torrent.search_rss(4)) == 1


async def test_edit_feed_rejects_invalid_or_duplicate_url(authed_client):
    async with Database() as db:
        await db.rss.add(make_rss_item(id=1, url="https://one.example/rss"))
        await db.rss.add(make_rss_item(id=2, url="https://two.example/rss"))
    endpoint = "/api/v1/rss/update/1"
    for url in [None, "", "file:///tmp/test", "broken"]:
        assert authed_client.patch(endpoint, json={"url": url}).status_code == 422
    assert (
        authed_client.patch(
            endpoint, json={"url": "https://two.example/rss"}
        ).status_code
        == 409
    )
    async with Database() as db:
        feed = await db.rss.search_id(1)
        assert feed is not None and feed.url == "https://one.example/rss"
