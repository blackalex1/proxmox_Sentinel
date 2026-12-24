"""Централизованный реестр фоновых asyncio-задач контроллера без monkey-patching stdlib."""

import asyncio
import logging
from typing import Coroutine, Optional, Any

_background_tasks: set[asyncio.Task] = set()


def _on_task_done(task: asyncio.Task) -> None:
    _background_tasks.discard(task)
    if task.cancelled():
        return
    try:
        exc = task.exception()
    except asyncio.CancelledError:
        return
    if exc:
        logging.error(
            "Unhandled exception in background task %s: %s",
            task.get_name(),
            exc,
            exc_info=exc,
        )


def spawn_background_task(
    coro: Coroutine[Any, Any, Any],
    *,
    name: Optional[str] = None,
) -> asyncio.Task:
    """Создает фоновую задачу, удерживает на нее сильную ссылку и логирует сбои."""
    task = asyncio.create_task(coro, name=name)
    _background_tasks.add(task)
    task.add_done_callback(_on_task_done)
    return task


def active_background_tasks() -> list[asyncio.Task]:
    """Возвращает снимок еще выполняющихся зарегистрированных фоновых задач."""
    current = asyncio.current_task()
    return [t for t in list(_background_tasks) if not t.done() and t is not current]


async def cancel_all_background_tasks(timeout: float = 1.5) -> None:
    """Корректно отменяет и ожидает завершения всех зарегистрированных фоновых задач."""
    tasks = active_background_tasks()
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    try:
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout)
        logging.info("all_background_services_successfully_terminated")
    except asyncio.TimeoutError:
        logging.warning("timeout_waiting_for_background_services_to_stop")
    except Exception as e:
        logging.error("error_stopping_background_services", e)
