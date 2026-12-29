import logging
from collections import Counter

from module.conf import settings

logger = logging.getLogger(__name__)

_failures: dict[str, Counter[tuple]] = {}


def reset_rename_attempts() -> None:
    _failures.clear()


class RenameAttempts:
    def __init__(self, instance_id: str):
        self.instance_id = instance_id
        self.limit = 0
        self._keys: dict[str, tuple] = {}
        self._counts: Counter[tuple] = Counter()

    def select(
        self,
        tasks: list[dict],
        replacements: set[str],
        offsets: dict[str, tuple[int, str]],
    ) -> list[dict]:
        self.limit = settings.bangumi_manage.max_rename_attempts
        self._keys.clear()
        if not self.limit:
            _failures.pop(self.instance_id, None)
            return tasks

        self._counts = _failures.setdefault(self.instance_id, Counter())
        for task in tasks:
            task_id = task["hash"]
            if task_id not in replacements:
                self._keys[task_id] = (
                    task_id,
                    task.get("added_on"),
                    task.get("name"),
                    task.get("save_path"),
                    task.get("tags"),
                    offsets.get(task_id),
                )
        for stale in self._counts.keys() - set(self._keys.values()):
            del self._counts[stale]
        return [
            task
            for task in tasks
            if task["hash"] in replacements
            or self._counts[self._keys[task["hash"]]] < self.limit
        ]

    def failed(self, task_id: str) -> None:
        key = self._keys.pop(task_id, None)
        if key is None:
            return
        self._counts[key] += 1
        if self._counts[key] == self.limit:
            logger.warning(
                "Reached rename attempt limit (%d) for %s on %s; automatic retries paused.",
                self.limit,
                key[2],
                self.instance_id,
            )

    def succeeded(self, task_id: str) -> None:
        key = self._keys.pop(task_id, None)
        if key is not None:
            self._counts.pop(key, None)
