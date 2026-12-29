"""手动投递已记录的未匹配种子（#1115）。"""

from dataclasses import dataclass

from pydantic import BaseModel

from module.conf import settings
from module.database import Database
from module.downloader import AddResult, DownloadClient, resolve_downloader_id
from module.downloader.path import manual_save_path, save_path_for
from module.models import Bangumi, ResponseModel, Torrent

# 下载器可能自行写库（如 aria2）。同一条记录只允许一次在途投递，
# 不在等待网络期间持有 SQLite 写锁。
_pending: set[int] = set()


def _error(code: int, en: str, zh: str) -> ResponseModel:
    return ResponseModel(status=False, status_code=code, msg_en=en, msg_zh=zh)


class OrphanDestination(BaseModel):
    downloader_id: str
    path: str
    can_browse: bool
    folders: list[str] | None = None


@dataclass
class _Target:
    torrent: Torrent
    rule: Bangumi | None
    downloader_id: str
    path: str


async def _resolve(
    db: Database, torrent_id: int, bangumi_id: int | None, folder: str | None
) -> _Target | ResponseModel:
    torrent = await db.torrent.search(torrent_id)
    if torrent is None or torrent.bangumi_id is not None:
        return _error(
            404,
            "Torrent not found in the unmatched list.",
            "该种子已不在未匹配列表中。",
        )
    if torrent.downloaded:
        return _error(409, "Torrent already submitted.", "该种子已提交给下载器。")

    rule = None
    if bangumi_id is not None:
        if folder is not None:
            return _error(
                422, "A rule determines its own folder.", "选择番剧规则后不能另设目录。"
            )
        rule = await db.bangumi.search_id(bangumi_id)
        if rule is None or rule.deleted:
            return _error(
                404, "Rule missing or disabled.", "所选番剧规则已删除或禁用。"
            )
    rss = await db.rss.search_id(torrent.rss_id) if torrent.rss_id is not None else None
    instance_id = resolve_downloader_id(
        rule.downloader_id if rule else None, rss.downloader_id if rss else None
    )
    root = settings.downloader_instance(instance_id).path
    if rule is not None:
        path = save_path_for(rule, root)
    else:
        try:
            path = manual_save_path(root, folder or "")
        except ValueError:
            return _error(
                422,
                "Enter a valid relative folder.",
                "请填写下载目录内的有效相对路径。",
            )
    return _Target(torrent, rule, instance_id, path)


async def orphan_destination(
    db: Database, torrent_id: int, bangumi_id: int | None, folder: str | None
) -> OrphanDestination | ResponseModel:
    """只预览时不连接下载器，显式浏览目录时才访问 qB。"""
    target = await _resolve(db, torrent_id, bangumi_id, folder)
    if isinstance(target, ResponseModel):
        return target
    instance = settings.downloader_instance(target.downloader_id)
    can_browse = target.rule is None and instance.type == "qbittorrent"
    folders = None
    if folder is not None and can_browse:
        try:
            async with DownloadClient(instance.id) as client:
                folders = await client.list_directories(target.path)
        except ConnectionError:
            pass  # 仍可手动输入目录
    return OrphanDestination(
        downloader_id=instance.id,
        path=target.path,
        can_browse=can_browse,
        folders=folders,
    )


async def download_orphan(
    db: Database, torrent_id: int, bangumi_id: int | None, folder: str | None = None
) -> ResponseModel:
    if torrent_id in _pending:
        return _error(409, "Submission in progress.", "该种子正在提交，请勿重复操作。")
    _pending.add(torrent_id)
    try:
        if bangumi_id is None and folder is None:
            folder = f"Unmatched/{torrent_id}"
        target = await _resolve(db, torrent_id, bangumi_id, folder)
        if isinstance(target, ResponseModel):
            return target
        torrent = target.torrent
        try:
            async with DownloadClient(target.downloader_id) as client:
                if target.rule is None:
                    result = await client.add_unmatched(torrent, target.path)
                else:
                    # add_torrent 会修改保存目录和实例，不能改写原规则或在失败时污染记录。
                    result = await client.add_torrent(
                        torrent.model_copy(), target.rule.model_copy()
                    )
        except ConnectionError:
            return _error(503, "Cannot connect to the downloader.", "无法连接下载器。")
        if result is AddResult.FAILED:
            return _error(
                502,
                "Submission not confirmed. Check the download client before retrying.",
                "未确认添加成功，请先在下载器中核对，再决定是否重试。",
            )
        if result not in (AddResult.ADDED, AddResult.DUPLICATE):
            return _error(
                409,
                "Submission is on hold. Check the download client.",
                "任务暂未投递，请核对下载器状态。",
            )

        # 已有任务的路径和标签没有改变，不能把它归给刚选的规则。
        duplicate = result is AddResult.DUPLICATE
        updated = await db.torrent.mark_orphan_submitted(
            torrent, target.downloader_id, None if duplicate else bangumi_id
        )
        if not updated:
            return _error(
                409,
                "The downloader has the task, but the record changed. Check the download client.",
                "下载器已受理，但记录已变更，请在下载器中核对。",
            )
        return ResponseModel(
            status=True,
            status_code=200,
            msg_en="Already in the downloader. The existing task was left unchanged."
            if duplicate
            else "Added to the download queue.",
            msg_zh="下载器中已有此任务，未更改原任务。"
            if duplicate
            else "已加入下载队列。",
        )
    finally:
        _pending.discard(torrent_id)
