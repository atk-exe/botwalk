import asyncio

import pytest
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import Command, CommandStart
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from botwalk import crawl, to_mermaid
from botwalk.telegram import html_error


def kb(*data, **extra):
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=d, callback_data=d)] for d in data]
    )


def bot_with(*data):
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        await message.answer("menu", reply_markup=kb(*data))

    return dp


def codes(report):
    return [(i.code, i.path[-1].payload) for i in report.issues]


async def test_healthy_bot_with_a_cycle_finishes_clean():
    dp = bot_with("a")

    @dp.callback_query(F.data == "a")
    async def a(q: CallbackQuery):
        await q.answer()
        await q.message.edit_text("page a", reply_markup=kb("b"))

    @dp.callback_query(F.data == "b")
    async def b(q: CallbackQuery):
        await q.answer()
        await q.message.edit_text("page b", reply_markup=kb("a"))

    report = await crawl(dp)
    assert report.ok and not report.issues
    assert [p[-1].payload for p in report.steps] == ["/start", "a", "b"]


async def test_dead_button():
    assert codes(await crawl(bot_with("nope"))) == [("dead-button", "nope")]


async def test_missing_answer_still_explores_further():
    dp = bot_with("a")

    @dp.callback_query(F.data == "a")
    async def a(q: CallbackQuery):
        await q.message.answer("x", reply_markup=kb("nope"))

    assert codes(await crawl(dp)) == [("no-answer", "a"), ("dead-button", "nope")]


async def test_crash_is_found_even_behind_an_error_handler():
    dp = bot_with("a")

    @dp.callback_query(F.data == "a")
    async def a(q: CallbackQuery):
        raise KeyError("price")

    @dp.errors()
    async def hide(event):
        return True

    report = await crawl(dp)
    assert codes(report) == [("crash", "a")]
    assert "KeyError" in report.issues[0].detail


async def test_timeout_and_own_timeout_error_are_different():
    dp = bot_with("slow", "own")

    @dp.callback_query(F.data == "slow")
    async def slow(q: CallbackQuery):
        await asyncio.sleep(10)

    @dp.callback_query(F.data == "own")
    async def own(q: CallbackQuery):
        raise TimeoutError("db")

    assert codes(await crawl(dp, timeout=0.05)) == [("timeout", "slow"), ("crash", "own")]


@pytest.mark.parametrize(
    ("data", "fragment"), [("x" * 65, "BUTTON_DATA_INVALID"), ("я" * 33, "66 bytes")]
)
async def test_callback_data_limit_is_in_bytes(data, fragment):
    report = await crawl(bot_with(data))
    assert report.issues[0].code == "crash" and fragment in report.issues[0].detail


async def test_swallowed_api_error_is_a_warning_but_not_modified_is_fine():
    dp = bot_with("same", "bad")

    @dp.callback_query(F.data == "same")
    async def same(q: CallbackQuery):
        await q.answer()
        try:
            await q.message.edit_text("menu", reply_markup=kb("same", "bad"))
        except Exception:
            pass

    @dp.callback_query(F.data == "bad")
    async def bad(q: CallbackQuery):
        await q.answer()
        try:
            await q.message.answer("a < b", parse_mode="HTML")
        except Exception:
            pass

    report = await crawl(dp)
    assert codes(report) == [("swallowed", "bad")] and report.ok


async def test_reply_keyboard_contact_and_returned_method():
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        keys = [[KeyboardButton(text="Phone", request_contact=True), KeyboardButton(text="Lost")]]
        return message.answer("hi", reply_markup=ReplyKeyboardMarkup(keyboard=keys))

    @dp.message(F.contact)
    async def contact(message: Message):
        await message.answer(message.contact.phone_number)

    assert codes(await crawl(dp)) == [("dead-button", "Lost")]


async def test_state_needs_input_then_continues():
    class Form(StatesGroup):
        name = State()

    router = Router()

    @router.message(Command("form"))
    async def ask(message: Message, state):
        await state.set_state(Form.name)
        await message.answer("name?")

    @router.message(Form.name)
    async def got(message: Message, state):
        await state.clear()
        await message.answer(f"hi {message.text}", reply_markup=kb("nope"))

    dp = Dispatcher()
    dp.include_router(router)
    assert codes(await crawl(dp, start=["/form"])) == [("needs-input", "/form")]
    report = await crawl(dp, start=["/form"], inputs={"Form:name": "Ann"})
    assert codes(report) == [("dead-button", "nope")]
    assert len(report.issues[0].path) == 3


async def test_global_bot_never_reaches_the_network_and_patch_is_undone():
    before = AiohttpSession.make_request
    other = Bot("7:REAL")
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        await other.send_message(message.chat.id, "from global", reply_markup=kb("nope"))

    assert codes(await crawl(dp)) == [("dead-button", "nope")]
    assert AiohttpSession.make_request is before


async def test_startup_data_is_available_and_storage_restored():
    dp = bot_with()
    storage = dp.fsm.storage
    log = []

    @dp.startup()
    async def up(dispatcher: Dispatcher):
        log.append("up")

    @dp.shutdown()
    async def down():
        log.append("down")

    await crawl(dp)
    assert log == ["up", "down"] and dp.fsm.storage is storage


async def test_limits_mark_report_as_truncated():
    dp = bot_with("0")

    @dp.callback_query()
    async def deeper(q: CallbackQuery):
        await q.answer()
        n = str(int(q.data) + 1)
        await q.message.edit_text(n, reply_markup=kb(n))

    assert (await crawl(dp, max_steps=5)).truncated
    assert (await crawl(dp, max_depth=3)).truncated


async def test_editing_a_photo_as_text_fails_like_telegram():
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        await message.answer_photo("file", caption="c", reply_markup=kb("a"))

    @dp.callback_query()
    async def a(q: CallbackQuery):
        await q.answer()
        await q.message.edit_text("x")

    report = await crawl(dp)
    assert "there is no text in the message to edit" in report.issues[0].detail


async def test_mermaid_escapes_labels():
    chart = to_mermaid(await crawl(bot_with('say "hi" <b>')))
    assert "&quot;hi&quot; &lt;b>" in chart and ":::broken" in chart


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("<b>x</b> &lt;3", True),
        ('<a href="https://e.x">x</a>', True),
        ("i <3 u", False),
        ("<b>x", False),
        ("<b><i>x</b></i>", False),
        ("<div>x</div>", False),
    ],
)
def test_html(text, ok):
    assert (html_error(text) is None) is ok


async def test_same_problem_in_another_state_is_reported_once():
    class Form(StatesGroup):
        name = State()

    dp = bot_with("ask", "nope")

    @dp.callback_query(F.data == "ask")
    async def ask(q: CallbackQuery, state):
        await q.answer()
        await state.set_state(Form.name)
        await q.message.edit_text("name?", reply_markup=kb("nope"))

    report = await crawl(dp)
    assert codes(report) == [("dead-button", "nope")]
    assert len(report.steps) == 4
