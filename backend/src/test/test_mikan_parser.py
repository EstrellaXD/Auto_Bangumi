"""Tests for the Mikan homepage parser's module-level cache."""

import importlib
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest

# `module.parser.analyser.__init__` re-exports the `mikan_parser` function under
# the same name as this submodule, shadowing the submodule on the package
# object — so `import module.parser.analyser.mikan_parser as x` would resolve
# to the function, not the module. Go through importlib to get the module.
mikan_parser_module = importlib.import_module("module.parser.analyser.mikan_parser")


def test_reset_cache_clears_mikan_cache():
    """reset_cache() must drop all cached homepage lookups (called on config
    reload so a changed endpoint stops serving stale results)."""
    mikan_parser_module._mikan_cache["https://mikanani.me/Home/Episode/stale"] = (
        "",
        "Stale Title",
    )
    assert len(mikan_parser_module._mikan_cache) > 0

    mikan_parser_module.reset_cache()

    assert len(mikan_parser_module._mikan_cache) == 0


def _page(html: str, url: str = "https://mikanani.me/Home/Episode/1"):
    return httpx2.Response(200, text=html, request=httpx2.Request("GET", url))


async def _parse_with_style(style: str):
    html = (
        f'<div class="bangumi-poster" style="{style}"></div>'
        '<p class="bangumi-title"><a href="/Home/Bangumi/1">葬送的芙莉莲 第二季</a></p>'
    )
    req = MagicMock()
    req.get_url = AsyncMock(return_value=_page(html))
    req.get_content = AsyncMock(return_value=None)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=req)
    ctx.__aexit__ = AsyncMock(return_value=None)
    homepage = f"https://mikanani.me/Home/Episode/{abs(hash(style))}"
    with patch.object(mikan_parser_module, "RequestContent", return_value=ctx):
        result = await mikan_parser_module.mikan_parser(homepage)
    return result, req


async def test_poster_url_without_quotes_is_parsed():
    """url() 不带引号时也能取到海报地址，不再因 split 越界抛 IndexError。"""
    result, req = await _parse_with_style(
        "background-image: url(/images/Bangumi/1.jpg?width=400)"
    )
    req.get_content.assert_awaited_once_with("https://mikanani.me/images/Bangumi/1.jpg")
    assert result == ("", "葬送的芙莉莲")


async def test_poster_style_without_url_skips_poster():
    result, req = await _parse_with_style("background-color: #000")
    req.get_content.assert_not_awaited()
    assert result == ("", "葬送的芙莉莲")


async def _parse_new_page(
    bangumi_id: int | None,
    title: str | None,
    api: dict | None,
    homepage: str = "https://mikanani.me/Home/Episode/new",
):
    data = json.dumps({"bangumiId": bangumi_id, "bangumiTitle": title})
    req = MagicMock()
    html = f'<script type="application/json" id="mikan-data">{data}</script>'
    req.get_url = AsyncMock(return_value=_page(html))
    req.get_json = AsyncMock(return_value=api)
    req.get_content = AsyncMock(return_value=None)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=req)
    ctx.__aexit__ = AsyncMock(return_value=None)
    mikan_parser_module.reset_cache()
    with patch.object(mikan_parser_module, "RequestContent", return_value=ctx):
        result = await mikan_parser_module.mikan_parser(homepage)
    return result, req


async def test_new_page_uses_embedded_data_and_public_api():
    result, req = await _parse_new_page(
        3060, "青之箱 第二季", {"coverUrl": "/images/Bangumi/1.jpg"}
    )
    req.get_json.assert_awaited_once_with("https://mikanani.me/api/v1/bangumi/3060")
    req.get_content.assert_awaited_once_with("https://mikanani.me/images/Bangumi/1.jpg")
    assert result == ("", "青之箱")


async def test_new_page_keeps_title_when_api_unavailable():
    result, _ = await _parse_new_page(3060, "青之箱 第二季", None)
    assert result == ("", "青之箱")


async def test_new_page_without_bangumi_raises_attribute_error():
    """未关联番剧的种子与旧版一致：抛 AttributeError，由元数据源跳过补全。"""
    with pytest.raises(AttributeError):
        await _parse_new_page(None, None, None)


async def test_redirected_mirror_uses_target_host():
    """mikanime.tv 跳转到主站后，页面、API 与海报都改用主站域名请求。"""
    _, req = await _parse_new_page(
        3060,
        "青之箱",
        {"coverUrl": "/images/Bangumi/1.jpg"},
        homepage="https://mikanime.tv/Home/Episode/1",
    )
    assert req.get_url.await_args.args == ("https://mikanani.me/Home/Episode/1",)
    req.get_json.assert_awaited_once_with("https://mikanani.me/api/v1/bangumi/3060")
    req.get_content.assert_awaited_once_with("https://mikanani.me/images/Bangumi/1.jpg")
