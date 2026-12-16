# meet-bot

Telegram-бот для встреч в группе: карточка встречи с RSVP (иду / может / не иду), выбор дня голосованием, место и бронь, напоминания за вечер и за 2 часа.

## Стек
Python 3.13, python-telegram-bot[job-queue] 22.x (polling), SQLite (`DB_PATH`, в Docker `/data/meet.db`), sentry-sdk (`SENTRY_DSN`, пусто — выключен). Один файл `bot.py`.

## Запуск
```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
TELEGRAM_BOT_TOKEN=... python bot.py
```

## Зависимости
`requirements.in` / `requirements-dev.in` — что ставим, `requirements*.txt` — lock с хешами. После правки `.in`: `pip-compile --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url -o requirements.txt requirements.in` (и так же для dev), на Python 3.13.

## Тесты и линт
```sh
ruff check . && ruff format --check . && pytest
```
`tests/test_bot.py` — скрипт с assert'ами на уровне модуля (поддельный Telegram, временная БД); pytest импортирует его и считает одним тестом. Хендлеры вызываются напрямую на фейках.

## Деплой
Образ собирает GitHub Actions (`.github/workflows/image.yml`) после зелёного CI на `main` и кладёт в GHCR: `ghcr.io/gabdykalyko/meet-bot:<sha>` и `:main`. Потом workflow вызывает деплой Coolify, и Coolify только скачивает `:main` (тип приложения Docker Compose, в `docker-compose.yaml` нет `build:`), на сервере ничего не собирается. Откат: Actions → Image → Run workflow с `sha` прошлого коммита. Volume `*-meet-data` на `/data` (SQLite). Не терять volume. Проверка: `ssh hokage docker ps` (контейнер с `*-meet-data`), логи — polling без ошибок; Conflict в первые секунды — это перекрытие со старым контейнером.

## Процесс
Только через PR: ветка → CI (ruff, pytest, docker build) зелёный → squash-merge. В `main` напрямую не пушим. Dependabot — раз в неделю, группами.

## Ресурсы
Лимит памяти `mem_limit: 128m` в `docker-compose.yaml`. Volume подключён как external с прежним именем, переименовывать его нельзя.
