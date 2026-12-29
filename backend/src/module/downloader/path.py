import logging
import re
from os import PathLike
from pathlib import PurePosixPath, PureWindowsPath
from typing import get_args

from ab_sdk import points
from ab_sdk.rename import CORE_ID, MediaFiles, MediaKind
from module.conf import PLATFORM, settings
from module.models import Bangumi, BangumiUpdate
from module.models.config import DOWNLOADER_POINT
from module.models.movie import Movie, MovieUpdate
from module.plugin import host as plugin_host

logger = logging.getLogger(__name__)

if PLATFORM == "Windows":
    # PLATFORM is a runtime config value, not the actual OS (`sys.platform`),
    # so the type checker can't special-case this branch: it checks both arms and
    # sees two incompatible bindings for the same name `Path`. Both classes
    # share the PurePath interface (.suffix/.parts/joining) used below.
    from pathlib import PureWindowsPath as Path
else:
    from pathlib import Path


_MEDIA_SUFFIXES = frozenset({".mp4", ".mkv"})
_SUBTITLE_SUFFIXES = frozenset({".ass", ".srt"})
_MEDIA_KINDS = get_args(MediaKind)

# Windows/qB 保留字符 + 控制字符：出现在路径片段里会被下载器拆成多级
# 目录或直接丢字（qB 静默截断），必须在拼路径前替换掉 (#721)
_ILLEGAL_PATH_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_path_fragment(name: str) -> str:
    """把单个路径片段（文件夹名或文件名，不含分隔符）里的保留字符替换为空格。

    多余空白折叠为单个空格；Windows 不允许目录/文件名以点或空格结尾，
    一并去掉。幂等：对已合法的名字原样返回。
    """
    cleaned = _ILLEGAL_PATH_CHARS_RE.sub(" ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned.rstrip(". ")


class SuffixMediaFiles:
    """宿主自带的 ``media_files`` Provider：按扩展名区分正片与字幕。"""

    def classify(self, path: str) -> MediaKind:
        suffix = Path(path).suffix.lower()
        if suffix in _MEDIA_SUFFIXES:
            return "media"
        if suffix in _SUBTITLE_SUFFIXES:
            return "subtitle"
        return "ignore"


def check_files(files: list[dict]):
    # 选中的实现未登记（插件停用或被熔断）时退回宿主实现
    providers = plugin_host.get_registry().providers(points.MEDIA_FILES)
    core = providers[CORE_ID]
    entry = providers.get(settings.plugins.slots.media_files) or core
    names = [f["name"] for f in files]

    def classify(media_files: MediaFiles) -> list[MediaKind]:
        return [media_files.classify(name) for name in names]

    ok, kinds = plugin_host.call_sync(
        entry,
        points.MEDIA_FILES,
        classify,
        lambda result: all(kind in _MEDIA_KINDS for kind in result),
    )
    if not ok:
        # 插件抛出异常或返回了无效类别（已计入熔断）：本次按宿主实现分类
        kinds = classify(core.factory())
    media_list = [name for name, kind in zip(names, kinds) if kind == "media"]
    subtitle_list = [name for name, kind in zip(names, kinds) if kind == "subtitle"]
    return media_list, subtitle_list


def path_to_bangumi(
    save_path: PathLike[str] | str, torrent_name: str = "", root: str | None = None
):
    """``root`` 为种子所在下载器实例的下载目录，缺省为默认实例的。"""
    # Use PureWindowsPath regardless of the host AB runs on: it accepts
    # both "\" and "/" separators, so a qBittorrent-on-Windows save_path
    # reaching a Linux AB still splits into segments correctly (#1016).
    save_parts = PureWindowsPath(save_path).parts
    download_parts = PureWindowsPath(root or settings.downloader.path).parts
    # Get bangumi name and season
    bangumi_name = ""
    season = 1
    for part in save_parts:
        if re.match(r"S\d+|[Ss]eason \d+", part):
            season = int(re.findall(r"\d+", part)[0])
        elif part not in download_parts:
            bangumi_name = part
    if not bangumi_name:
        bangumi_name = torrent_name
    return bangumi_name, season


def file_depth(file_path: PathLike[str] | str):
    return len(Path(file_path).parts)


def is_ep(file_path: PathLike[str] | str):
    return file_depth(file_path) <= 2


def _media_folder(data: Bangumi | BangumiUpdate | Movie | MovieUpdate) -> str:
    title = data.official_title or "Unknown Bangumi"
    folder = sanitize_path_fragment(f"{title} ({data.year})" if data.year else title)
    if folder:
        return folder
    # 标题全由保留字符组成时清洗结果为空——不能让所有这类条目
    # 坍缩到同一个下载目录里
    return "Unknown Bangumi"


def gen_save_path(
    data: Bangumi | BangumiUpdate | Movie | MovieUpdate, root: str | None = None
) -> str:
    """Generate save path for a bangumi.

    ``root`` 为目标下载器实例的下载目录，缺省为默认实例的。

    The save path uses the adjusted season number (season + season_offset)
    so files are saved directly to the correct season folder.

    Movies use a flat "Title (Year)" layout with no season subfolder, and
    specials/OVA/OAD land in "Season 0" (Jellyfin/Plex convention) instead of
    being interleaved with regular episodes.
    """
    folder = _media_folder(data)
    episode_type = getattr(data, "episode_type", "episode")
    if isinstance(data, (Movie, MovieUpdate)) or episode_type == "movie":
        # 电影/剧场版：Title (Year)/Title (Year).ext，不建 Season 子目录
        return str(Path(root or settings.downloader.path) / folder)
    # Apply season_offset to get the adjusted season number for the folder
    adjusted_season = data.season + getattr(data, "season_offset", 0)
    # 季号下限：普通剧集最小为 1——偏移到 Season 0 会被 Plex/Jellyfin 当作
    # 特别篇；只有特别篇（special）允许合法落入第 0 季
    min_season = 0 if episode_type == "special" else 1
    if adjusted_season < min_season:
        adjusted_season = data.season
        logger.warning(
            f"Season offset would result in invalid season for {data.official_title}, using original season"
        )
    save_path = (
        Path(root or settings.downloader.path) / folder / f"Season {adjusted_season}"
    )
    return str(save_path)


def rule_subfolder(value: str, root: str) -> str:
    path_type = PureWindowsPath if PureWindowsPath(root).drive else PurePosixPath
    base = path_type(root)
    path = path_type(value.replace("\\", "/"))
    if not base.is_absolute() or (
        PureWindowsPath(value).drive and not path.is_absolute()
    ):
        raise ValueError("Invalid download directory")
    if path.anchor:
        path = path.relative_to(base)
    if not path.parts or any(
        part.strip() != part
        or part.endswith(".")
        or _ILLEGAL_PATH_CHARS_RE.search(part)
        for part in path.parts
    ):
        raise ValueError("Invalid download subfolder")
    return path.as_posix()


def saved_subfolder(data: Bangumi | BangumiUpdate) -> str | None:
    if not data.save_path:
        return None
    roots = [
        settings.downloader_instance(item.id).path
        for item in settings.plugins.instances
        if item.point == DOWNLOADER_POINT
    ]
    for root in sorted(roots, key=len, reverse=True):
        try:
            relative = rule_subfolder(data.save_path, root)
        except ValueError:
            continue
        if PureWindowsPath(data.save_path) == PureWindowsPath(
            gen_save_path(data, root)
        ):
            return None
        return relative
    return None


def rule_save_path(data: Bangumi | BangumiUpdate, root: str, folder: str | None) -> str:
    if not folder:
        return gen_save_path(data, root)
    base = PureWindowsPath(root) if PureWindowsPath(root).drive else PurePosixPath(root)
    return str(base / folder)


def save_path_for(data: Bangumi | BangumiUpdate, root: str) -> str:
    """番剧在某个下载器实例上的保存目录。

    已存的目录在该实例下载目录之下时沿用；否则它是按另一个实例的下载目录
    生成的（默认实例切换、规则的实例被删除、订阅指向别的实例），按 ``root``
    重新生成。用 PureWindowsPath 比较，``\\`` 与 ``/`` 分隔的目录都能认出。
    """
    if data.save_path and PureWindowsPath(data.save_path).is_relative_to(
        PureWindowsPath(root)
    ):
        return data.save_path
    return rule_save_path(data, root, saved_subfolder(data))


def rule_name(data: Bangumi):
    name = (
        f"[{data.group_name}] {data.official_title} S{data.season}"
        if settings.bangumi_manage.group_tag
        else f"{data.official_title} S{data.season}"
    )
    return name
