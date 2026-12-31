"""An in-memory stand-in for the Telegram Bot API.

It keeps one private chat, answers the calls bots usually make, and rejects the
same mistakes the real API rejects, so a bot fails here the way it would in
production. Nothing in this module touches the network.
"""

from __future__ import annotations

import html
import re
import typing
from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any

from aiogram import Bot
from aiogram.client.default import Default
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import TelegramMethod
from aiogram.types import (
    Chat,
    ChatMemberMember,
    File,
    InlineKeyboardMarkup,
    Message,
    MessageId,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    User,
)

FAKE_TOKEN = "42:BOTWALK"
BOT_USER = User(id=42, is_bot=True, first_name="botwalk", username="botwalk_bot")
USER = User(id=1001, is_bot=False, first_name="Walker", username="walker", language_code="en")
CHAT = Chat(id=USER.id, type="private", first_name="Walker", username="walker")

HTML_TAGS = {
    "a", "b", "blockquote", "code", "del", "em", "i", "ins", "pre", "s", "span",
    "strike", "strong", "tg-emoji", "tg-spoiler", "tg-time", "u",
}  # fmt: skip
_BAD_LT = re.compile(r"<(?!/?[a-zA-Z])")


class UnsupportedMethod(NotImplementedError):
    """The bot called an API method botwalk has no canned answer for."""


class _HTMLChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.error: str | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag not in HTML_TAGS:
            self.error = self.error or f'unsupported start tag "{tag}"'
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            self.error = self.error or f'unexpected end tag "{tag}"'


def html_error(text: str) -> str | None:
    """Return why Telegram would refuse this HTML, or None if it looks fine."""
    if _BAD_LT.search(text):
        return 'unescaped "<"'
    checker = _HTMLChecker()
    checker.feed(text)
    checker.close()
    if checker.error is None and checker.stack:
        return f'can\'t find end tag for "{checker.stack[-1]}"'
    return checker.error


def _plain(text: str, parse_mode: str | None) -> str:
    if parse_mode and parse_mode.lower() == "html":
        return html.unescape(re.sub(r"<[^>]+>", "", text))
    return text


def _length(text: str) -> int:
    """Telegram counts UTF-16 code units, not Python characters."""
    return len(text.encode("utf-16-le")) // 2


class FakeTelegram(BaseSession):
    """aiogram session that talks to an in-memory chat instead of Telegram."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.rejected: list[str] = []
        self.messages: dict[int, Message] = {}
        self.touched: list[int] = []
        self.reply_keyboard: ReplyKeyboardMarkup | None = None
        self.keyboard_changed = False
        self._next_id = 1

    def reset(self) -> None:
        self.messages.clear()
        self.reply_keyboard = None
        self._next_id = 1
        self.begin_step()

    def begin_step(self) -> None:
        self.calls = []
        self.rejected = []
        self.touched = []
        self.keyboard_changed = False

    def new_id(self) -> int:
        self._next_id += 1
        return self._next_id - 1

    async def close(self) -> None:
        return None

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        yield b""

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        self.calls.append(method)
        name = method.__api_method__
        self._validate(bot, method)
        if name == "getMe":
            return BOT_USER
        if name == "getChatMember":
            return ChatMemberMember(user=USER)
        if name == "getFile":
            return File(file_id="file", file_unique_id="file", file_path="file")
        if name.startswith("editMessage"):
            return self._edit(bot, method)
        if name in {"deleteMessage", "deleteMessages"}:
            ids = getattr(method, "message_ids", None) or [getattr(method, "message_id", 0)]
            if self._is_ours(method):
                for message_id in ids:
                    if self.messages.pop(message_id, None) is None and name == "deleteMessage":
                        self._reject(method, "message to delete not found")
            return True
        returns = method.__returning__
        if returns is bool:
            return True
        if returns is Message:
            return self._send(bot, method)
        if returns is MessageId:
            return MessageId(message_id=self._send(bot, method).message_id)
        if typing.get_origin(returns) is list:
            (item,) = typing.get_args(returns)
            if item is Message:
                return [self._send(bot, method) for _ in getattr(method, "media", [None])]
            return []
        if returns is str:
            return "https://t.me/botwalk"
        if returns is int:
            return 1
        raise UnsupportedMethod(f"{name} is not supported by botwalk yet")

    def _reject(self, method: TelegramMethod[Any], reason: str) -> typing.NoReturn:
        self.rejected.append(f"{method.__api_method__}: {reason}")
        raise TelegramBadRequest(method=method, message=f"Bad Request: {reason}")

    @staticmethod
    def _parse_mode(bot: Bot, method: TelegramMethod[Any]) -> str | None:
        mode = getattr(method, "parse_mode", None)
        return bot.default[mode.name] if isinstance(mode, Default) else mode

    @staticmethod
    def _is_ours(method: TelegramMethod[Any]) -> bool:
        return str(getattr(method, "chat_id", CHAT.id)) == str(CHAT.id)

    def _validate(self, bot: Bot, method: TelegramMethod[Any]) -> None:
        name = method.__api_method__
        mode = self._parse_mode(bot, method)
        for field, limit in (("text", 4096), ("caption", 1024)):
            value = getattr(method, field, None)
            if not isinstance(value, str):
                continue
            if name == "answerCallbackQuery":
                if _length(value) > 200:
                    self._reject(method, "MESSAGE_TOO_LONG (callback answers allow 200 characters)")
                continue
            entities = getattr(method, "entities", None) or getattr(
                method, "caption_entities", None
            )
            if mode and mode.lower() == "html" and not entities:
                if problem := html_error(value):
                    self._reject(method, f"can't parse entities: {problem}")
            plain = _plain(value, mode)
            if field == "text" and not plain.strip():
                self._reject(method, "message text is empty")
            if _length(plain) > limit:
                self._reject(method, f"{field} is too long ({_length(plain)} > {limit})")
        markup = getattr(method, "reply_markup", None)
        if isinstance(markup, InlineKeyboardMarkup):
            for button in (b for row in markup.inline_keyboard for b in row):
                if not button.text.strip():
                    self._reject(method, "inline button text is empty")
                payload = button.callback_data
                if payload is not None and not 1 <= len(payload.encode()) <= 64:
                    self._reject(
                        method,
                        f'BUTTON_DATA_INVALID: callback_data of "{button.text}" is '
                        f"{len(payload.encode())} bytes, allowed 1-64",
                    )
                extra = {"text", "style", "icon_custom_emoji_id"}
                if not button.model_dump(exclude_none=True, exclude=extra):
                    self._reject(method, f'inline button "{button.text}" has no action')

    def _send(self, bot: Bot, method: TelegramMethod[Any]) -> Message:
        markup = getattr(method, "reply_markup", None)
        ours = self._is_ours(method)
        if ours and isinstance(markup, ReplyKeyboardMarkup):
            self.reply_keyboard = markup
            self.keyboard_changed = True
        elif ours and isinstance(markup, ReplyKeyboardRemove):
            self.reply_keyboard = None
        text = getattr(method, "text", None)
        caption = getattr(method, "caption", None)
        mode = self._parse_mode(bot, method)
        chat_id = getattr(method, "chat_id", CHAT.id)
        message = Message(
            message_id=self.new_id(),
            date=datetime.now(timezone.utc),
            chat=CHAT
            if ours
            else Chat(id=chat_id if isinstance(chat_id, int) else -1, type="group"),
            from_user=BOT_USER,
            text=_plain(text, mode) if isinstance(text, str) else None,
            caption=_plain(caption, mode) if isinstance(caption, str) else None,
            reply_markup=markup if isinstance(markup, InlineKeyboardMarkup) else None,
        ).as_(bot)
        if ours:
            self.messages[message.message_id] = message
            self.touched.append(message.message_id)
        return message

    def _edit(self, bot: Bot, method: TelegramMethod[Any]) -> Any:
        if getattr(method, "inline_message_id", None) or not self._is_ours(method):
            return True
        old = self.messages.get(getattr(method, "message_id", None) or 0)
        if old is None:
            self._reject(method, "message to edit not found")
        name = method.__api_method__
        mode = self._parse_mode(bot, method)
        update: dict[str, Any] = {"reply_markup": getattr(method, "reply_markup", None)}
        text = getattr(method, "text", None)
        if name == "editMessageText" and isinstance(text, str):
            if old.text is None:
                self._reject(method, "there is no text in the message to edit")
            update["text"] = _plain(text, mode)
        elif name == "editMessageCaption":
            caption = getattr(method, "caption", None)
            update["caption"] = _plain(caption, mode) if isinstance(caption, str) else None
        elif name == "editMessageMedia":
            caption = getattr(getattr(method, "media", None), "caption", None)
            update.update(text=None, caption=caption if isinstance(caption, str) else None)
        new = old.model_copy(update=update).as_(bot)
        same = (new.text, new.caption, new.reply_markup) == (
            old.text,
            old.caption,
            old.reply_markup,
        )
        if same and name in {"editMessageText", "editMessageCaption", "editMessageReplyMarkup"}:
            self._reject(method, "message is not modified")
        self.messages[new.message_id] = new
        self.touched.append(new.message_id)
        return new


@contextmanager
def network_blocked(fake: FakeTelegram) -> Iterator[None]:
    """Send calls of *any* Bot in the process to the fake, including global ones."""
    original = AiohttpSession.make_request

    async def redirected(
        self: AiohttpSession, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        return await fake.make_request(bot, method, timeout)

    AiohttpSession.make_request = redirected  # type: ignore[method-assign,assignment]
    try:
        yield
    finally:
        AiohttpSession.make_request = original  # type: ignore[method-assign]
