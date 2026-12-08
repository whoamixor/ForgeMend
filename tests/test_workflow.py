import asyncio

import pytest

from bot.menus import main_menu, with_back
from bot.workflow import WorkflowManager


async def test_same_request_cached():
    wm, calls = WorkflowManager(), []

    async def handler():
        calls.append(1)
        return "result"

    first = await wm.run(1, "make a page", handler)
    second = await wm.run(1, "make a page", handler)
    assert (first.value, first.cached) == ("result", False)
    assert (second.value, second.cached) == ("result", True)
    assert len(calls) == 1


async def test_concurrent_same_user_locked():
    wm, gate = WorkflowManager(), asyncio.Event()

    async def slow():
        await gate.wait()
        return 1

    task = asyncio.create_task(wm.run(1, "a", slow))
    await asyncio.sleep(0)
    with pytest.raises(RuntimeError, match="WORKFLOW_LOCKED"):
        await wm.run(1, "b", slow)
    gate.set()
    await task


async def test_different_request_and_reset():
    wm, calls = WorkflowManager(), []

    async def handler():
        calls.append(1)
        return len(calls)

    await wm.run(1, "a", handler)
    await wm.run(1, "b", handler)
    assert len(calls) == 2
    wm.reset(1)
    assert not (await wm.run(1, "a", handler)).cached


def test_menus_have_callbacks_and_back():
    data = [b.callback_data for row in main_menu().inline_keyboard for b in row]
    assert data == ["menu:codegen", "menu:keys", "menu:apk", "menu:status", "menu:help"]
    assert with_back().inline_keyboard[-1][0].callback_data == "menu:main"
