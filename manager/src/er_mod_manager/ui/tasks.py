from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, Signal


class _TaskBridge(QObject):
    completed = Signal(str, object)
    failed = Signal(str, str)


class TaskRunner(QObject):
    """Small Qt-safe task adapter with one serial executor for file mutations."""

    completed = Signal(str, object)
    failed = Signal(str, str)
    busy_changed = Signal(bool, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._read_executor = ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="er-mm-read",
        )
        self._write_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="er-mm-write",
        )
        self._labels: dict[str, str] = {}
        self._bridges: dict[str, _TaskBridge] = {}
        self._closing = False

    @property
    def busy(self) -> bool:
        return bool(self._labels)

    def submit_read(self, label: str, callback: Callable[[], Any]) -> str:
        return self._submit(self._read_executor, label, callback)

    def submit_write(self, label: str, callback: Callable[[], Any]) -> str:
        return self._submit(self._write_executor, label, callback)

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._read_executor.shutdown(wait=True, cancel_futures=True)
        self._write_executor.shutdown(wait=True, cancel_futures=True)
        self._bridges.clear()
        self._labels.clear()

    def _submit(
        self,
        executor: ThreadPoolExecutor,
        label: str,
        callback: Callable[[], Any],
    ) -> str:
        if self._closing:
            raise RuntimeError("任务执行器已关闭")
        task_id = uuid4().hex
        bridge = _TaskBridge(self)
        bridge.completed.connect(self._on_bridge_completed, Qt.ConnectionType.QueuedConnection)
        bridge.failed.connect(self._on_bridge_failed, Qt.ConnectionType.QueuedConnection)
        self._bridges[task_id] = bridge
        self._labels[task_id] = label
        self.busy_changed.emit(True, label)
        future = executor.submit(callback)
        future.add_done_callback(
            lambda done, current=task_id, target=bridge: self._deliver(
                current,
                target,
                done,
            )
        )
        return task_id

    def _deliver(self, task_id: str, bridge: _TaskBridge, future: Future[Any]) -> None:
        try:
            result = future.result()
        except Exception as exc:  # noqa: BLE001  # pragma: no cover
            bridge.failed.emit(task_id, str(exc))
        else:
            bridge.completed.emit(task_id, result)

    def _on_bridge_completed(self, task_id: str, result: object) -> None:
        if not self._finish(task_id):
            return
        self.completed.emit(task_id, result)

    def _on_bridge_failed(self, task_id: str, detail: str) -> None:
        if not self._finish(task_id):
            return
        self.failed.emit(task_id, detail)

    def _finish(self, task_id: str) -> bool:
        bridge = self._bridges.pop(task_id, None)
        self._labels.pop(task_id, None)
        if bridge is not None:
            bridge.deleteLater()
        if self._closing or bridge is None:
            return False
        if self._labels:
            remaining = next(reversed(self._labels.values()))
            self.busy_changed.emit(True, remaining)
        else:
            self.busy_changed.emit(False, "")
        return True
