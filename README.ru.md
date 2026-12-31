# botwalk

[English version](README.md)

Сам проходит по всем кнопкам вашего бота на aiogram 3 и показывает, какие сломаны. Писать тесты не нужно, токен и подключение к Telegram тоже не нужны.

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

## Установка

Из копии этого репозитория (Python 3.10+):

```bash
pip install .
```

## Запуск

Укажите свой `Dispatcher` или функцию (обычную или async), которая его возвращает:

```bash
botwalk mybot.main:dp
botwalk mybot.main:create_dispatcher --parse-mode HTML
```

> **Обработчики выполняются по-настоящему.** botwalk подменяет Telegram, но не вашу базу, оплату и другие сервисы. Запускайте с тестовой базой и тестовыми ключами.

Если бот ждёт текст, подскажите, что ввести в этом состоянии:

```bash
botwalk mybot.main:dp --input "Order:address=Ленина, 1" --input "Order:phone=+70000000000"
```

| Параметр | Что делает |
|---|---|
| `--start TEXT` | первое сообщение, можно несколько; по умолчанию `/start` |
| `--input STATE=TEXT` | что ввести в состоянии FSM |
| `--parse-mode HTML` | нужен, если у вашего `Bot` задан parse mode по умолчанию |
| `--map menu.md` | сохраняет карту меню в Mermaid, сломанные шаги красные |
| `--json` | отчёт для программ |
| `--strict` | считать предупреждения ошибками |
| `--max-steps`, `--max-depth`, `--timeout` | ограничения: 300 шагов, глубина 8, 5 секунд на шаг |
| `--no-startup` | не запускать обработчики startup и shutdown |

Код выхода: `0` — ошибок нет, `1` — найдены проблемы, `2` — неверные параметры. Поэтому проверку легко добавить в CI одной строкой.

## Что находит

| Код | Уровень | Проблема |
|---|---|---|
| `dead-button` | ошибка | у кнопки нет обработчика |
| `crash` | ошибка | обработчик упал, даже если ошибку скрыл error handler |
| `no-answer` | ошибка | не вызван `callback.answer()`, кнопка бесконечно грузится |
| `timeout` | ошибка | обработчик не уложился во время |
| `swallowed` | предупреждение | Telegram отклонил бы запрос, а бот скрыл ошибку |
| `needs-input` | предупреждение | бот ждёт текст, нужен `--input` |
| `silent` | предупреждение | бот обработал шаг, но ничего не показал |
| `unstable` | предупреждение | при повторе пути кнопка исчезла |
| `unsupported` | предупреждение | метод API, который botwalk пока не умеет имитировать |

Поддельный Telegram также отклоняет `callback_data` длиннее 64 байт, битый HTML, слишком длинный текст, правку без изменений и правку текста у сообщения с фото.

## Из Python

```python
from botwalk import crawl
from mybot.main import dp


async def test_every_button_works():  # нужен pytest-asyncio
    report = await crawl(dp)
    assert report.ok, report.issues
```

## Как это работает

Перед каждой новой кнопкой botwalk очищает чат и состояние FSM и повторяет путь с первого сообщения. Кнопка нажимается один раз в каждом состоянии FSM. Любой `Bot` со стандартной сессией aiogram, даже глобальный, перенаправляется в поддельный Telegram.

## Ограничения

- Только aiogram 3, один пользователь, один личный чат.
- Ваша база данных между повторами не сбрасывается.
- Если есть обработчик «на всё подряд», неизвестные кнопки выглядят рабочими.
- MarkdownV2 не проверяется.
- Ссылки, веб-приложения и оплата перечисляются, но не нажимаются.
- Кнопки из сообщений, которые позже пришлёт фоновая задача, могут быть пропущены.

## Участие

Полезнее всего сообщения об ошибках с маленьким ботом, на котором проблема повторяется. Для работы с кодом:

```bash
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

Лицензия MIT.
