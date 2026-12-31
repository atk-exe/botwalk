"""Breadth-first walk over every button a bot shows."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, Contact, Location, Message, Update

from .telegram import (
    BOT_USER,
    CHAT,
    FAKE_TOKEN,
    USER,
    FakeTelegram,
    UnsupportedMethod,
    network_blocked,
)

Kind = Literal["say", "click", "press"]
Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Step:
    """One user action: say a text, click an inline button, press a reply button."""

    kind: Kind
    label: str
    payload: str

    def __str__(self) -> str:
        return self.label if self.kind == "say" else f"[{self.label}]"


Path = tuple[Step, ...]


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    path: Path
    detail: str


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    steps: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    truncated: bool = False

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class _Outcome:
    handled: bool = True
    error: BaseException | None = None
    timed_out: bool = False


class Crawler:
    """Walks one dispatcher. Handlers really run, so give it test dependencies."""

    def __init__(
        self,
        dispatcher: Dispatcher,
        *,
        start: Sequence[str] = ("/start",),
        inputs: Mapping[str, str] | None = None,
        parse_mode: str | None = None,
        max_depth: int = 8,
        max_steps: int = 300,
        timeout: float = 5.0,
        startup: bool = True,
    ) -> None:
        self.dp = dispatcher
        self.start = tuple(start)
        self.inputs = dict(inputs or {})
        self.max_depth = max_depth
        self.max_steps = max_steps
        self.timeout = timeout
        self.startup = startup
        self.telegram = FakeTelegram()
        self.bot = Bot(
            FAKE_TOKEN,
            session=self.telegram,
            default=DefaultBotProperties(parse_mode=parse_mode),
        )
        self._update_id = 0
        self._caught: BaseException | None = None

    async def run(self) -> Report:
        report = Report()
        original_storage = self.dp.fsm.storage

        async def remember_error(handler: Any, event: Any, data: dict[str, Any]) -> Any:
            self._caught = event.exception
            return await handler(event, data)

        self.dp.errors.outer_middleware.register(remember_error)
        try:
            with network_blocked(self.telegram):
                data = {"dispatcher": self.dp, "bots": [self.bot], **self.dp.workflow_data}
                data.pop("bot", None)
                if self.startup:
                    await self.dp.emit_startup(bot=self.bot, **data)
                try:
                    await self._walk(report)
                finally:
                    if self.startup:
                        await self.dp.emit_shutdown(bot=self.bot, **data)
        finally:
            self.dp.errors.outer_middleware.unregister(remember_error)
            self.dp.fsm.storage = original_storage
        return report

    async def _walk(self, report: Report) -> None:
        queue: deque[Path] = deque((Step("say", text, text),) for text in self.start)
        seen: set[tuple[str, str, str | None]] = set()
        reported: set[tuple[str, str, str, str]] = set()
        while queue:
            if len(report.steps) >= self.max_steps:
                report.truncated = True
                return
            path = queue.popleft()
            reached, outcome = await self._replay(path)
            if not reached:
                report.issues.append(
                    Issue(
                        "unstable",
                        "warning",
                        path,
                        "the button was there once but disappeared when the path was replayed",
                    )
                )
                continue
            report.steps.append(path)
            issues = self._judge(path, outcome)
            for issue in issues:
                # The same button can be reached in several FSM states; report it once.
                mark = (issue.code, path[-1].kind, path[-1].payload, issue.detail)
                if mark not in reported:
                    reported.add(mark)
                    report.issues.append(issue)
            if any(i.severity == "error" and i.code != "no-answer" for i in issues):
                continue
            state = await self._state()
            following = self._buttons(report)
            if state is not None and state in self.inputs:
                text = self.inputs[state]
                following.append(Step("say", text, text))
            elif state is not None and not following:
                report.issues.append(
                    Issue(
                        "needs-input",
                        "warning",
                        path,
                        f"the bot waits for input in state {state}; "
                        f'pass --input "{state}=some text" to go further',
                    )
                )
            for step in following:
                key = (step.kind, step.payload, state)
                if key in seen:
                    continue
                seen.add(key)
                if len(path) >= self.max_depth:
                    report.truncated = True
                else:
                    queue.append((*path, step))

    async def _replay(self, path: Path) -> tuple[bool, _Outcome]:
        """Start a fresh chat and repeat the whole path; the last step is measured."""
        self.telegram.reset()
        self.dp.fsm.storage = MemoryStorage()
        outcome = _Outcome()
        for step in path:
            self.telegram.begin_step()
            update = self._update(step)
            if update is None:
                return False, outcome
            outcome = await self._feed(update)
        return True, outcome

    async def _feed(self, update: Update) -> _Outcome:
        self._caught = None
        outcome = _Outcome()

        async def feed() -> Any:
            result = await self.dp.feed_update(self.bot, update)
            if isinstance(result, TelegramMethod):  # `return message.answer(...)` style
                await self.bot(result)
            return result

        try:
            outcome.handled = await asyncio.wait_for(feed(), self.timeout) is not UNHANDLED
        except asyncio.TimeoutError as error:
            # wait_for cancels us; a TimeoutError raised by the bot itself is a crash
            if self._caught is None and error.__cause__ is not None:
                outcome.timed_out = True
            else:
                outcome.error = error
        except Exception as error:  # noqa: BLE001 - any bot failure is a finding
            outcome.error = error
        if outcome.error is None and self._caught is not None:
            outcome.error = self._caught
        return outcome

    def _update(self, step: Step) -> Update | None:
        self._update_id += 1
        now = datetime.now(timezone.utc)
        if step.kind == "click":
            for message in reversed(self.telegram.messages.values()):
                markup = message.reply_markup
                rows = markup.inline_keyboard if markup else []
                if any(b.callback_data == step.payload for row in rows for b in row):
                    query = CallbackQuery(
                        id=str(self._update_id),
                        from_user=USER,
                        chat_instance="botwalk",
                        message=message,
                        data=step.payload,
                    )
                    return Update(update_id=self._update_id, callback_query=query)
            return None
        content: dict[str, Any] = {"text": step.payload}
        if step.kind == "press":
            keyboard = self.telegram.reply_keyboard
            rows = keyboard.keyboard if keyboard else []
            button = next((b for row in rows for b in row if b.text == step.payload), None)
            if button is None:
                return None
            if button.request_contact:
                contact = Contact(phone_number="+10000000000", first_name="Walker", user_id=USER.id)
                content = {"contact": contact}
            elif button.request_location:
                content = {"location": Location(latitude=0.0, longitude=0.0)}
        message = Message(
            message_id=self.telegram.new_id(), date=now, chat=CHAT, from_user=USER, **content
        )
        return Update(update_id=self._update_id, message=message)

    def _judge(self, path: Path, outcome: _Outcome) -> list[Issue]:
        step = path[-1]

        def issue(code: str, severity: Severity, detail: str) -> Issue:
            return Issue(code, severity, path, detail)

        if outcome.timed_out:
            return [issue("timeout", "error", f"no result after {self.timeout:g} s")]
        if isinstance(outcome.error, UnsupportedMethod):
            return [issue("unsupported", "warning", str(outcome.error))]
        if outcome.error is not None:
            name = type(outcome.error).__name__
            return [issue("crash", "error", f"{name}: {outcome.error}")]
        if not outcome.handled:
            what = f"callback_data={step.payload!r}" if step.kind == "click" else repr(step.payload)
            return [issue("dead-button", "error", f"no handler for {what}")]
        found = []
        names = [call.__api_method__ for call in self.telegram.calls]
        if step.kind == "click" and "answerCallbackQuery" not in names:
            found.append(
                issue("no-answer", "error", "callback is never answered, the button keeps loading")
            )
        if not names:
            found.append(issue("silent", "warning", "the bot handled this but showed nothing"))
        for reason in self.telegram.rejected:
            if "message is not modified" not in reason:
                found.append(issue("swallowed", "warning", f"API error was hidden: {reason}"))
        return found

    async def _state(self) -> str | None:
        context = self.dp.fsm.get_context(bot=self.bot, chat_id=CHAT.id, user_id=USER.id)
        return await context.get_state()

    def _buttons(self, report: Report) -> list[Step]:
        steps: list[Step] = []
        for message_id in dict.fromkeys(self.telegram.touched):
            message = self.telegram.messages.get(message_id)
            markup = message.reply_markup if message else None
            for button in (b for row in (markup.inline_keyboard if markup else []) for b in row):
                if button.callback_data is not None:
                    steps.append(Step("click", button.text, button.callback_data))
                elif button.text not in report.skipped:
                    report.skipped.append(button.text)
        keyboard = self.telegram.reply_keyboard if self.telegram.keyboard_changed else None
        for reply in (b for row in (keyboard.keyboard if keyboard else []) for b in row):
            special = (
                reply.web_app or reply.request_poll or reply.request_users or reply.request_chat
            )
            if not special:
                steps.append(Step("press", reply.text, reply.text))
            elif reply.text not in report.skipped:
                report.skipped.append(reply.text)
        return steps


async def crawl(dispatcher: Dispatcher, **options: Any) -> Report:
    """Walk the bot and return a report. Options are those of :class:`Crawler`."""
    return await Crawler(dispatcher, **options).run()


__all__ = ["BOT_USER", "Crawler", "Issue", "Report", "Step", "crawl"]
