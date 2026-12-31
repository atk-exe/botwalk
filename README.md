# botwalk

[Русская версия](README.ru.md)

Clicks through every button of your aiogram 3 bot and tells you which ones are broken. You don't write tests, and it needs no token and no Telegram connection.

```console
$ botwalk examples.broken_shop:dp --input "Order:address=Main st. 1"
ERROR   no-answer: /start > [Delivery]
        callback is never answered, the button keeps loading
ERROR   dead-button: /start > [Support]
        no handler for callback_data='support'
ERROR   crash: /start > [Catalog] > [Cocoa]
        KeyError: 'cocoa'
ERROR   crash: /start > [Catalog] > [Tea] > [Buy] > Main st. 1
        TelegramBadRequest: Telegram server says - Bad Request: can't parse entities: can't find end tag for "b"

10 steps walked, 4 errors, 0 warnings
```

## Install

From a clone of this repository (Python 3.10+):

```bash
pip install .
```

## Use

Point it at your `Dispatcher`, or at a function (sync or async) that returns one:

```bash
botwalk mybot.main:dp
botwalk mybot.main:create_dispatcher --parse-mode HTML
```

> **Handlers really run.** botwalk replaces Telegram, not your database, payments or other HTTP services. Use a test database and test keys.

If the bot asks for text, say what to type in that state:

```bash
botwalk mybot.main:dp --input "Order:address=Main st. 1" --input "Order:phone=+10000000000"
```

| Option | Meaning |
|---|---|
| `--start TEXT` | first message, repeatable; default `/start` |
| `--input STATE=TEXT` | what to type in an FSM state |
| `--parse-mode HTML` | set it if your `Bot` has a default parse mode |
| `--map menu.md` | save a Mermaid map of the menu, broken steps in red |
| `--json` | machine-readable report |
| `--strict` | fail on warnings too |
| `--max-steps`, `--max-depth`, `--timeout` | limits: 300 steps, 8 deep, 5 s per step |
| `--no-startup` | skip startup and shutdown hooks |

Exit code: `0` no errors, `1` problems found, `2` wrong arguments. That makes it a one-line CI check.

## What it finds

| Code | Level | Problem |
|---|---|---|
| `dead-button` | error | no handler for the button |
| `crash` | error | the handler raised, even if an error handler hid it |
| `no-answer` | error | `callback.answer()` is never called, so the button keeps loading |
| `timeout` | error | the handler did not finish in time |
| `swallowed` | warning | Telegram would reject a call, and the bot hid the error |
| `needs-input` | warning | the bot waits for text; pass `--input` |
| `silent` | warning | the bot handled the step but showed nothing |
| `unstable` | warning | the button vanished when the path was repeated |
| `unsupported` | warning | the bot used an API method botwalk can't imitate yet |

The fake Telegram also rejects `callback_data` over 64 bytes, broken HTML, texts that are too long, unchanged edits, and text edits of a photo message.

## From Python

```python
from botwalk import crawl
from mybot.main import dp


async def test_every_button_works():  # with pytest-asyncio
    report = await crawl(dp)
    assert report.ok, report.issues
```

## How it works

Before each new button, botwalk clears the chat and FSM state and replays the path from the first message. A button is clicked once per FSM state. Every `Bot` that uses aiogram's default session is redirected to the fake Telegram, including a global one.

## Limits

- aiogram 3 only, one user, one private chat.
- Your own database is not reset between replays.
- A catch-all handler makes unknown buttons look handled.
- MarkdownV2 is not checked.
- Links, web apps and payment buttons are listed, not clicked.
- Buttons in messages sent later by background tasks may be missed.

## Contributing

Bug reports with a small bot that reproduces the problem are the most useful. To work on the code:

```bash
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

MIT license.
