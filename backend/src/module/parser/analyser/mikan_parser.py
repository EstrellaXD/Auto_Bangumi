import json
import logging
import re
from collections import OrderedDict
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from module.network import RequestContent
from module.utils import save_image

logger = logging.getLogger(__name__)

# In-memory cache for Mikan homepage lookups. Keyed by per-episode homepage
# URL, so it is bounded (LRU-ish, oldest-evicted) rather than unlimited.
_MIKAN_CACHE_MAX = 512
_mikan_cache: OrderedDict[str, tuple[str, str]] = OrderedDict()

# 选择新版界面的 Cookie，新版页面才带 <script id="mikan-data">
_NEW_UI_HEADERS = {"Cookie": "mikan-ui=yuzu"}

# 海报 style 中 url() 的地址，引号可有可无
_POSTER_URL_RE = re.compile(r"url\(\s*['\"]?([^'\")\s]+)")


def reset_cache() -> None:
    """清空 Mikan 主页解析缓存。配置重载后必须调用，否则会继续返回旧配置下
    缓存的结果。"""
    _mikan_cache.clear()


def _cache_result(homepage: str, result: tuple[str, str]) -> tuple[str, str]:
    if len(_mikan_cache) >= _MIKAN_CACHE_MAX:
        _mikan_cache.popitem(last=False)
    _mikan_cache[homepage] = result
    return result


def _read_classic_page(soup: BeautifulSoup) -> tuple[str, str]:
    """从旧版页面读取番剧标题与海报路径。

    页面抓取失败或没有关联番剧时元素不存在，抛出的 AttributeError 由调用方处理。
    """
    poster_div = soup.find("div", {"class": "bangumi-poster"}).get("style")  # ty: ignore[missing-union-attribute]
    title = soup.select_one('p.bangumi-title a[href^="/Home/Bangumi/"]').text  # ty: ignore[missing-union-attribute]
    poster_match = _POSTER_URL_RE.search(str(poster_div)) if poster_div else None
    return title, poster_match.group(1).split("?")[0] if poster_match else ""


async def _fetch_page(req: RequestContent, homepage: str) -> tuple[str, str]:
    """返回页面内容与实际提供页面的站点根地址；抓取失败时内容为空。

    mikanime.tv 会跳转到主站：httpx 跳转时丢掉 Cookie，且跳转后的路径变成小写，
    图片会 404。因此跨域跳转后在目标域名上重新请求，后续地址也用目标域名。
    """
    host = urlparse(homepage).hostname
    page = await req.get_url(homepage, headers=_NEW_UI_HEADERS)
    if page and page.url.host != host:
        host = page.url.host
        page = await req.get_url(str(page.url), headers=_NEW_UI_HEADERS)
    return page.text if page else "", f"https://{host}"


async def _read_page(req: RequestContent, content: str, root: str) -> tuple[str, str]:
    """返回番剧标题与海报路径，优先使用新版页面内嵌的结构化数据与 Public API v1。

    新旧界面并行期间默认仍是旧版，没有结构化数据时按旧版页面解析。
    """
    soup = BeautifulSoup(content, "html.parser")
    data_tag = soup.find("script", id="mikan-data")
    episode = json.loads(data_tag.text) if data_tag else {}
    if not episode.get("bangumiId"):
        return _read_classic_page(soup)
    bangumi = await req.get_json(f"{root}/api/v1/bangumi/{episode['bangumiId']}")
    return episode["bangumiTitle"], (bangumi or {}).get("coverUrl") or ""


async def mikan_parser(homepage: str) -> tuple[str, str]:
    if homepage in _mikan_cache:
        return _mikan_cache[homepage]
    async with RequestContent() as req:
        content, root = await _fetch_page(req, homepage)
        title, poster_path = await _read_page(req, content, root)
        official_title = re.sub(r"第.*季", "", title).strip()
        if not poster_path:
            return _cache_result(homepage, ("", official_title))
        poster_url = f"{root}{poster_path}"
        img = await req.get_content(poster_url)
        suffix = poster_path.split(".")[-1]
        # save_image 在图片下载失败（img 为 None）时返回 None
        poster_link = await save_image(img, suffix, source_url=poster_url) or ""
        return _cache_result(homepage, (poster_link, official_title))


if __name__ == "__main__":
    import asyncio

    homepage = (
        "https://mikanani.me/Home/Episode/c89b3c6f0c1c0567a618f5288b853823c87a9862"
    )
    print(asyncio.run(mikan_parser(homepage)))
