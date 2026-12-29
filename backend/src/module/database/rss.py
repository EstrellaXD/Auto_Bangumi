import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import and_, col, delete, select

from module.models import RSSItem, RSSUpdate, Torrent

logger = logging.getLogger(__name__)


class RSSDatabase:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, data: RSSItem) -> bool:
        statement = select(RSSItem).where(RSSItem.url == data.url)
        result = await self.session.execute(statement)
        db_data = result.scalar_one_or_none()
        if db_data:
            if not db_data.enabled:
                # 删除番剧时孤儿 RSS 会被停用（#1053）；重新订阅同一 URL 表达了
                # 恢复更新的意图，必须重新启用，否则番剧会静默断更（#1095）。
                db_data.enabled = True
                self.session.add(db_data)
                await self.session.commit()
                logger.info("Re-enabled disabled RSS Item %s.", data.url)
                return True
            logger.debug("RSS Item %s already exists.", data.url)
            return False
        else:
            logger.debug("RSS Item %s not exists, adding...", data.url)
            self.session.add(data)
            await self.session.commit()
            await self.session.refresh(data)
            return True

    async def add_all(self, data: list[RSSItem]):
        if not data:
            return
        urls = [item.url for item in data]
        statement = select(RSSItem.url).where(col(RSSItem.url).in_(urls))
        result = await self.session.execute(statement)
        existing_urls = set(result.scalars().all())
        new_items = [item for item in data if item.url not in existing_urls]
        if new_items:
            self.session.add_all(new_items)
            await self.session.commit()
            logger.debug("Batch inserted %s RSS items.", len(new_items))

    async def update(self, _id: int, data: RSSUpdate) -> bool:
        statement = select(RSSItem).where(RSSItem.id == _id)
        result = await self.session.execute(statement)
        db_data = result.scalar_one_or_none()
        if not db_data:
            return False
        dict_data = data.model_dump(exclude_unset=True)
        if "url" in dict_data and data.url != db_data.url:
            db_data.connection_status = None
            db_data.last_checked_at = None
            db_data.last_error = None
        for key, value in dict_data.items():
            setattr(db_data, key, value)
        self.session.add(db_data)
        await self.session.commit()
        return True

    async def enable(self, _id: int) -> bool:
        statement = select(RSSItem).where(RSSItem.id == _id)
        result = await self.session.execute(statement)
        db_data = result.scalar_one_or_none()
        if not db_data:
            return False
        db_data.enabled = True
        self.session.add(db_data)
        await self.session.commit()
        return True

    async def enable_batch(self, ids: list[int]):
        statement = select(RSSItem).where(col(RSSItem.id).in_(ids))
        result = await self.session.execute(statement)
        for item in result.scalars().all():
            item.enabled = True
        await self.session.commit()

    async def disable(self, _id: int) -> bool:
        statement = select(RSSItem).where(RSSItem.id == _id)
        result = await self.session.execute(statement)
        db_data = result.scalar_one_or_none()
        if not db_data:
            return False
        db_data.enabled = False
        self.session.add(db_data)
        await self.session.commit()
        return True

    async def disable_batch(self, ids: list[int]):
        statement = select(RSSItem).where(col(RSSItem.id).in_(ids))
        result = await self.session.execute(statement)
        for item in result.scalars().all():
            item.enabled = False
        await self.session.commit()

    async def search_id(self, _id: int) -> RSSItem | None:
        return await self.session.get(RSSItem, _id)

    async def search_url(self, url: str) -> RSSItem | None:
        # url 仅有索引而无唯一约束（去重只在 add() 里做），遗留库可能存在
        # 重复行，用 first() 而非 scalar_one_or_none() 以免抛 MultipleResultsFound
        statement = select(RSSItem).where(RSSItem.url == url)
        result = await self.session.execute(statement)
        return result.scalars().first()

    async def search_all(self) -> list[RSSItem]:
        result = await self.session.execute(select(RSSItem))
        return list(result.scalars().all())

    async def search_active(self) -> list[RSSItem]:
        result = await self.session.execute(select(RSSItem).where(RSSItem.enabled))
        return list(result.scalars().all())

    async def delete(self, _id: int) -> bool:
        try:
            # 先删除引用该 RSS 的 torrent，避免外键约束报错
            await self.session.execute(
                delete(Torrent).where(col(Torrent.rss_id) == _id)
            )
            await self.session.execute(delete(RSSItem).where(col(RSSItem.id) == _id))
            await self.session.commit()
            return True
        except Exception as e:
            await self.session.rollback()
            logger.error(f"Delete RSS Item failed. Because: {e}")
            return False

    async def delete_all(self):
        try:
            # 先删除所有引用 RSS 的 torrent，避免外键约束报错
            rss_id_not_null = col(Torrent.rss_id).is_not(None)
            await self.session.execute(delete(Torrent).where(rss_id_not_null))
            await self.session.execute(delete(RSSItem))
            await self.session.commit()
        except Exception as e:
            await self.session.rollback()
            logger.error(f"Delete all RSS Items failed. Because: {e}")
