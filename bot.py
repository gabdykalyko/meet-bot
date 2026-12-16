"""Hokage Meet: plan a get-together in a group chat.

One card per meetup in the group: organizer, time, place, booking, who's coming. The organizer edits it in a
private chat with the bot, so the group isn't flooded with questions. The bot never reads the group's messages:
it only sees its commands, button taps and poll votes.
"""

import asyncio
import contextlib
import datetime as dt
import html
import logging
import os
import re
import sqlite3
import urllib.error
import urllib.request
from collections import defaultdict, deque
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import sentry_sdk
from sentry_sdk.integrations.httpx import HttpxIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from telegram import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Update,
)
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.error import BadRequest, Conflict, NetworkError, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PollAnswerHandler,
    filters,
)

TZ = ZoneInfo(os.environ.get("BOT_TZ", "Asia/Almaty"))
DB_PATH = os.environ.get("DB_PATH", "meet.db")
REMIND_DAY_BEFORE_AT = dt.time(19, 0)
REMIND_SOON = dt.timedelta(hours=2)
VOTE_DAYS = 7
MAX_TITLE = 80
MAX_PLACE = 300
MAX_NOTE = 200
MAX_CHOICES = 8  # meetups offered as buttons when a place has no card to go to
MAX_OFFERS = 50  # pending place suggestions kept per chat; older ones are dropped
MAX_ACTIVE = 25  # active meetups per chat: more are refused, /meets lists this many
CREATE_LIMIT, CREATE_WINDOW = 5, 600  # meetups one person may start in a chat per 10 minutes

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
WEEKDAY_PATTERNS = {  # whole words only: "чтобы" or "среди" are not days
    0: r"пн|понедельник\w*",
    1: r"вт|вторник\w*",
    2: r"ср|сред[аеуы]",
    3: r"чт|четверг\w*",
    4: r"пт|пятниц\w*",
    5: r"сб|суббот\w*",
    6: r"вс|воскресень\w*",
}
MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
MONTH_PREFIXES = ["янв", "фев", "мар", "апр", "мая", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
MONTH_OF_PREFIX = {p: (i if i < 5 else i - 1) + 1 for i, p in enumerate(MONTH_PREFIXES)}
MONTH_OF_PREFIX["мая"] = MONTH_OF_PREFIX["май"] = 5

GO, MAYBE, NO = "go", "maybe", "no"
RSVP_LABELS = {GO: "✅ Иду", MAYBE: "🤔 Может", NO: "❌ Не иду"}
CANT = "😢 Не могу на этой неделе"

GROUP_HELP = (
    "📅 Я помогаю собраться.\n\n"
    "Создать встречу:\n"
    "• /meet@{bot} Шашлыки в субботу\n"
    "• @{bot} Шашлыки в сб 18:00\n"
    "• ответом на чьё-то сообщение про встречу: отметьте меня (@{bot}) или напишите /meet@{bot}\n"
    "• ответом на это сообщение: просто напишите, например, «Шашлыки в субботу 18:00»\n\n"
    "В чате появится карточка: кто организатор, когда, где, есть ли бронь и кто идёт. "
    "Каждый отмечается кнопками ✅ Иду / 🤔 Может / ❌ Не иду.\n\n"
    "Время и место можно написать ответом на карточку: ссылкой из 2GIS, адресом или геолокацией "
    "(организатор и админы записывают сразу, от остальных — предложение с кнопкой «Принять»). "
    "Если в чате одна встреча, подойдёт и «@{bot} Место <ссылка>».\n\n"
    "Организатор заполняет время и место в личке со мной (кнопка «✏️ Изменить»), "
    "может запустить голосование за день. Накануне в 19:00 и за 2 часа до встречи я напомню тем, кто идёт.\n\n"
    "/meets@{bot} — ближайшие встречи.\n\n"
    "💡 Если в группе несколько ботов, Telegram может отдать команду без @{bot} не мне. "
    "Сделайте меня админом и включите только право «Закреплять сообщения»: тогда сработает и простой /meet, "
    "а карточки я буду закреплять: от админов всегда, от участников — если в группе им можно закреплять.\n\n"
    "🔒 Переписку я не читаю: вижу только команды, сообщения, где меня отметили или ответили мне, и нажатия кнопок."
)
REPLY_HINT = (
    "Не понял, что за встреча. Ответьте названием и, если нужно, днём и временем: «Шашлыки в субботу 18:00». "
    "Или напишите /meet@{bot} Шашлыки в субботу."
)
PRIVATE_HELP = (
    "📅 Я помогаю собраться компанией: время, место, бронь и кто идёт — в одной карточке в группе.\n\n"
    "Добавьте меня в группу и напишите там /meet Шашлыки."
)
TOO_MANY = (
    "В чате уже {n} активных встреч, новую не создаю. "
    "Отмените лишние: /meets → карточка → «✏️ Изменить» → «🚫 Отменить»."
)
TOO_FAST = "Слишком много встреч подряд. Попробуйте через несколько минут."
PRIVATE_ONLY = "Меню изменения работает в личке со мной: нажмите «✏️ Изменить» под карточкой."
STALE = "Эта встреча уже закрыта."
NOT_ALLOWED = (
    "Менять встречу может организатор или админ группы.\n\n"
    "Если вы админ и пишете анонимно, Telegram скрывает это от меня: сделайте меня админом группы "
    "(права можно не давать)."
)
ASK = {
    "title": "✏️ Как назовём встречу? Например: Шашлыки у Олега",
    "when": (
        "🕖 Когда? Напишите, например:\n"
        "• пт 19:00\n• завтра 20:00\n• 20.12 19:30\n• 20 декабря\n• 19:00 — только время, день останется прежним"
    ),
    "place": "📍 Где? Напишите название и адрес, вставьте ссылку из 2GIS или отправьте геолокацию 📎",
    "booking": "📌 Детали брони? Например: столик на 8, на имя Олега",
}


# --- words and dates -----------------------------------------------------------


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    if n % 10 == 1:
        return one
    if 2 <= n % 10 <= 4:
        return few
    return many


def esc(text: str | None) -> str:
    return html.escape(text or "")


def human_date(date: dt.date) -> str:
    return f"{WEEKDAYS[date.weekday()]}, {date.day} {MONTHS[date.month - 1]}"


def safe_date(year: int, month: int, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day)
    except (ValueError, OverflowError):  # "31 февраля", "99999999999 декабря"
        return None


def upcoming_date(today: dt.date, month: int, day: int, year: int | None = None) -> dt.date | None:
    """A typed day without a year: in December "05.01" is next January, but "10.12" stays a recent past day
    (so the bot can say it has passed instead of planning a year ahead)."""
    if year is not None:
        return safe_date(year if year > 100 else 2000 + year, month, day)
    date = safe_date(today.year, month, day)
    if date and (today - date).days > 60:
        date = safe_date(today.year + 1, month, day)
    return date


def weekday_of(word: str) -> int | None:
    return next((d for d, pattern in WEEKDAY_PATTERNS.items() if re.fullmatch(pattern, word)), None)


def parse_when(text: str, today: dt.date, strict: bool = True) -> tuple[dt.date | None, dt.time | None] | None:
    """Day and/or time from "пт 19:00", "завтра в 20", "20.12 19:30", "20 декабря"; None if not understood.

    strict: every word must be part of the day or time (what the organizer types into "Когда").
    Not strict: pick them out of an ordinary message ("шашлыки в субботу в 18:00?"), ignoring the rest.
    """
    words = re.findall(r"[a-zа-яё]+|\d{1,2}[:./]\d{1,2}(?:[./]\d{2,4})?|\d+", text.lower().replace("ё", "е"))
    date = time = None
    i = 0
    while i < len(words):
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        understood = True
        if w in ("в", "во", "к", "на", "часов", "час", "ч", "вечера", "утра", "дня"):
            pass
        elif w == "сегодня":
            date = today
        elif w == "завтра":
            date = today + dt.timedelta(days=1)
        elif w == "послезавтра":
            date = today + dt.timedelta(days=2)
        elif (weekday := weekday_of(w)) is not None:
            date = today + dt.timedelta(days=(weekday - today.weekday()) % 7)
        elif m := re.fullmatch(r"(\d{1,2}):(\d{2})", w):
            if int(m[1]) <= 23 and int(m[2]) <= 59:
                time = dt.time(int(m[1]), int(m[2]))
            else:
                understood = False
        elif m := re.fullmatch(r"(\d{1,2})([./])(\d{1,2})(?:[./](\d{2,4}))?", w):
            first, sep, second, year = int(m[1]), m[2], m[3], m[4]
            day_month = upcoming_date(today, int(second), first, int(year) if year else None)
            if day_month:  # "20.12" is a date...
                date = day_month
            elif not year and sep == "." and len(second) == 2 and first <= 23 and int(second) <= 59:
                time = dt.time(first, int(second))  # ...and "19.30" a time
            else:
                understood = False
        elif w.isdigit():
            month = next((n for p, n in MONTH_OF_PREFIX.items() if nxt.startswith(p)), None)
            if month and (day_month := upcoming_date(today, month, int(w))):
                date = day_month
                i += 1
            elif int(w) <= 23 and (
                i > 0 and words[i - 1] in ("в", "к", "на") or nxt in ("часов", "час", "ч", "вечера", "утра", "дня")
            ):
                h = int(w)
                if nxt == "вечера" and h < 12:
                    h += 12
                time = dt.time(h, 0)
            else:
                understood = False
        else:
            understood = False
        if not understood and strict:
            return None
        i += 1
    if date is None and time is None:
        return None
    if not strict and date and date < today:
        date = None  # a past day in chat talk is not the plan
        if time is None:
            return None
    return date, time


def meet_title(text: str) -> str:
    """A card title from a chat message: its first line, without mentions, cut to fit."""
    line = next((part for part in text.splitlines() if part.strip()), "")
    line = re.sub(r"@\w+", "", line).strip(" ,.!?:;-—")
    line = re.sub(r"\s+", " ", line)
    if len(line) > 60:
        line = line[:59].rsplit(" ", 1)[0] + "…"
    return line[:1].upper() + line[1:] if line else ""


def when_text(date: dt.date | None, time: dt.time | None, voting: bool) -> str:
    if date and time:
        return f"{human_date(date)}, {time:%H:%M}"
    if date:
        return f"{human_date(date)}, время пока не назначено"
    if voting:
        return "🗳 голосуем за день"
    if time:
        return f"в {time:%H:%M}, день пока не назначен"
    return "пока не назначено"


SERVICE_HOSTS = (  # known map services: the link's host is verified, so the service name is shown instead of it
    (re.compile(r"(^|\.)2gis\.[a-z]+$"), "2GIS", False),
    (re.compile(r"(^|\.)yandex\.[a-z.]+$"), "Яндекс Карты", True),
    (re.compile(r"(^|\.)(google\.[a-z.]+|maps\.app\.goo\.gl)$"), "Google Maps", True),
)  # (host, name, "map" must be in the link: yandex.ru and google.com are more than maps)


def map_service(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for pattern, name, needs_map in SERVICE_HOSTS:
        if pattern.search(host) and (not needs_map or "map" in url.lower()):
            return name
    return None


def place_html(place: str | None) -> str:
    if not place:
        return "пока не выбрано"
    m = re.search(r"https?://\S+", place)
    if not m:
        return esc(place)
    host = urlsplit(m[0]).hostname
    if not host:
        return esc(place)
    label = place.replace(m[0], "").strip(" ,—-")
    service = map_service(m[0])
    if service:
        return (
            f'<a href="{esc(m[0])}">{esc(label)}</a> ({service})'
            if label
            else (f'<a href="{esc(m[0])}">открыть в {service}</a>')
        )
    return f'<a href="{esc(m[0])}">{esc(label or "на карте")}</a> ({esc(host)})'  # the site is visible, not hidden


# A bare 2GIS link gets the venue's name from the page title, once, when the place is saved. Only 2GIS hosts are ever
# fetched, also after redirects (go.2gis.com is a short link): the bot must not become a way to reach other servers.
TITLE_TIMEOUT, TITLE_MAX_BYTES = 3, 256 * 1024
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
TWOGIS_HOST = re.compile(r"(^|\.)2gis\.[a-z]+$")


def is_2gis_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname and TWOGIS_HOST.search(parts.hostname.lower()))


def title_name(page: str) -> str | None:
    """ "Пинта, паб, улица Абая, 1, Алматы — 2ГИС" -> "Пинта"."""
    m = TITLE_RE.search(page)
    if not m:
        return None
    title = re.sub(r"[\x00-\x1f\x7f]", " ", html.unescape(m[1])).strip()
    title = re.split(r"\s[—–|-]\s", title)[0]
    name = title.split(",")[0].strip()
    if not name or len(name) > 60 or re.search(r"2\s?(gis|ги[сc])|https?:|<|>", name, re.IGNORECASE):
        return None
    return name


class _TwoGisOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_2gis_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect leaves 2GIS", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_2gis_title(url: str) -> str | None:
    """The venue name behind a 2GIS link, or None on any trouble."""
    try:
        opener = urllib.request.build_opener(_TwoGisOnly)
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; meet-bot)"})
        with opener.open(request, timeout=TITLE_TIMEOUT) as response:
            if not is_2gis_url(response.geturl()):
                return None
            return title_name(response.read(TITLE_MAX_BYTES).decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001 - a name is a nicety: the link alone is a fine place
        log.info("2gis name not resolved: %s", type(e).__name__)
        return None


async def named_place(place: str) -> str:
    """A place that is just a 2GIS link becomes "<name> <link>"; everything else stays as typed."""
    place = place.strip()
    if not URL_RE.fullmatch(place) or map_service(place) != "2GIS" or not is_2gis_url(place):
        return place
    try:
        name = await asyncio.wait_for(asyncio.to_thread(fetch_2gis_title, place), TITLE_TIMEOUT * 2)
    except Exception:  # noqa: BLE001
        return place
    return f"{name} {place}"[:MAX_PLACE] if name and len(place) + len(name) < MAX_PLACE else place


PLACE_PREFIX = re.compile(r"^\s*(?:📍|место(?!\w))\s*[:\-—]?\s*", re.IGNORECASE)
URL_RE = re.compile(r"https?://\S+")
MAP_HOST = re.compile(
    r"(^|\.)(2gis\.[a-z]+|go\.2gis\.com|ya\.cc|maps\.app\.goo\.gl|g\.page|waze\.com|openstreetmap\.org|maps\.apple\.com)$"
)
MAP_SITE = re.compile(r"(^|\.)(yandex|google)\.[a-z.]+$")  # these count as a map only with "map" in the link
STREET = re.compile(
    r"(?<!\w)(?:ул|улица|пр|пр-т|просп|проспект|мкр|микрорайон|бульвар|б-р|пер|переулок|наб|набережная|шоссе|пл|площадь)"
    r"(?!\w)\.?",
    re.IGNORECASE,
)


def geo_place(location) -> str:
    return f"Точка на карте https://2gis.kz/geo/{location.longitude},{location.latitude}"


def is_map_link(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return bool(MAP_HOST.search(host) or (MAP_SITE.search(host) and "map" in url.lower()))


def place_of(message, bot_username: str = "") -> str | None:
    """A place named in a message: a venue or shared location, a map link, "Место ..."/"📍 ..." or an address."""
    venue = getattr(message, "venue", None)
    if venue:
        geo = geo_place(venue.location).removeprefix("Точка на карте ")
        label = ", ".join(x for x in (venue.title, venue.address) if x)
        return f"{label[: MAX_PLACE - len(geo) - 1]} {geo}".strip()
    location = getattr(message, "location", None)
    if location:
        return geo_place(location)
    text = message.text or message.caption or ""
    if bot_username:
        text = re.sub(re.escape(f"@{bot_username}"), "", text, flags=re.IGNORECASE)
    text = text.strip()
    prefixed = PLACE_PREFIX.match(text)
    if prefixed:
        return text[prefixed.end() :].strip()[:MAX_PLACE] or None
    urls = URL_RE.findall(text)
    if any(is_map_link(u) for u in urls):
        return text[:MAX_PLACE]
    if not urls and STREET.search(text) and re.search(r"\d", text) and len(text) <= 150:
        return text[:MAX_PLACE]
    return None


def mention(user_id: int, name: str) -> str:
    if user_id > 0:
        return f'<a href="tg://user?id={user_id}">{esc(name)}</a>'
    return esc(name)


# --- storage -------------------------------------------------------------------


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, message_id INTEGER, title TEXT NOT NULL,
            organizer_id INTEGER NOT NULL, organizer_name TEXT NOT NULL,
            date TEXT, time TEXT, place TEXT,
            booked INTEGER NOT NULL DEFAULT 0, booking_note TEXT,
            poll_id TEXT, poll_message_id INTEGER, poll_dates TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            reminded_day TEXT, reminded_soon TEXT
        );
        CREATE TABLE IF NOT EXISTS rsvps (
            meet_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL,
            at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (meet_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS votes (
            poll_id TEXT NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, options TEXT NOT NULL,
            PRIMARY KEY (poll_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS editing (user_id INTEGER PRIMARY KEY, meet_id INTEGER NOT NULL, field TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS place_offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, meet_id INTEGER, author_id INTEGER NOT NULL, author_name TEXT NOT NULL,
            place TEXT NOT NULL
        );
        """
    )
    return conn


@contextlib.contextmanager
def db():
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


FIELDS = (
    "id, chat_id, message_id, title, organizer_id, organizer_name, date, time, place, booked, booking_note, "
    "poll_id, poll_message_id, poll_dates, status, reminded_day, reminded_soon"
)


def get_meet(conn: sqlite3.Connection, meet_id: int) -> dict | None:
    row = conn.execute(f"SELECT {FIELDS} FROM meets WHERE id = ?", (meet_id,)).fetchone()
    if not row:
        return None
    meet = dict(zip([f.strip() for f in FIELDS.split(",")], row, strict=True))
    meet["date"] = dt.date.fromisoformat(meet["date"]) if meet["date"] else None
    meet["time"] = dt.time.fromisoformat(meet["time"]) if meet["time"] else None
    return meet


def create_meet(conn: sqlite3.Connection, chat_id: int, title: str, organizer_id: int, organizer_name: str) -> int:
    cur = conn.execute(
        "INSERT INTO meets (chat_id, title, organizer_id, organizer_name) VALUES (?, ?, ?, ?)",
        (chat_id, title[:MAX_TITLE], organizer_id, organizer_name),
    )
    return cur.lastrowid


def set_when(conn: sqlite3.Connection, meet_id: int, date: dt.date | None, time: dt.time | None) -> None:
    """Change the day and/or time; reminders start over, since the meetup moved."""
    meet = get_meet(conn, meet_id)
    date = date or meet["date"]
    time = time or meet["time"]
    conn.execute(
        "UPDATE meets SET date = ?, time = ?, reminded_day = NULL, reminded_soon = NULL WHERE id = ?",
        (date.isoformat() if date else None, time.strftime("%H:%M") if time else None, meet_id),
    )


def set_rsvp(conn: sqlite3.Connection, meet_id: int, user_id: int, name: str, status: str) -> str | None:
    """Tap a status; tapping the same one again takes it back. Returns the new status."""
    row = conn.execute("SELECT status FROM rsvps WHERE meet_id = ? AND user_id = ?", (meet_id, user_id)).fetchone()
    if row and row[0] == status:
        conn.execute("DELETE FROM rsvps WHERE meet_id = ? AND user_id = ?", (meet_id, user_id))
        return None
    conn.execute(
        """INSERT INTO rsvps (meet_id, user_id, name, status) VALUES (?, ?, ?, ?)
           ON CONFLICT (meet_id, user_id) DO UPDATE SET name = excluded.name, status = excluded.status, at = CURRENT_TIMESTAMP""",
        (meet_id, user_id, name, status),
    )
    return status


def rsvps(conn: sqlite3.Connection, meet_id: int) -> dict[str, list[tuple[int, str]]]:
    out = {GO: [], MAYBE: [], NO: []}
    for user_id, name, status in conn.execute(
        "SELECT user_id, name, status FROM rsvps WHERE meet_id = ? ORDER BY at, rowid", (meet_id,)
    ):
        out[status].append((user_id, name))
    return out


# --- the card ------------------------------------------------------------------


def card_text(conn: sqlite3.Connection, meet: dict) -> str:
    people = rsvps(conn, meet["id"])
    head = {"cancelled": "🚫 Отменена: ", "done": "✅ Прошла: "}.get(meet["status"], "📅 ")
    lines = [
        f"{head}<b>{esc(meet['title'])}</b>",
        "",
        f"👤 Организатор: {esc(meet['organizer_name'])}",
        f"🕖 Когда: {when_text(meet['date'], meet['time'], bool(meet['poll_id']))}",
        f"📍 Где: {place_html(meet['place'])}",
    ]
    if meet["booked"]:
        lines.append("📌 Бронь: ✅ есть" + (f" — {esc(meet['booking_note'])}" if meet["booking_note"] else ""))
    else:
        lines.append("📌 Бронь: пока нет")
    lines.append("")
    going = people[GO]
    lines.append(f"✅ Идут ({len(going)}): " + (", ".join(esc(n) for _, n in going) if going else "пока никто"))
    if people[MAYBE]:
        lines.append(f"🤔 Может ({len(people[MAYBE])}): " + ", ".join(esc(n) for _, n in people[MAYBE]))
    if people[NO]:
        lines.append(f"❌ Не идут ({len(people[NO])}): " + ", ".join(esc(n) for _, n in people[NO]))
    return "\n".join(lines)


def card_markup(meet: dict, bot_username: str) -> InlineKeyboardMarkup | None:
    if meet["status"] != "active":
        return None
    mid = meet["id"]
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(label, callback_data=f"r:{mid}:{status}") for status, label in RSVP_LABELS.items()],
            [InlineKeyboardButton("✏️ Изменить", url=f"https://t.me/{bot_username}?start=m{mid}")],
        ]
    )


def edit_menu(meet: dict) -> tuple[str, InlineKeyboardMarkup]:
    mid = meet["id"]
    rows = [
        [
            InlineKeyboardButton("✏️ Название", callback_data=f"e:{mid}:title"),
            InlineKeyboardButton("🕖 Когда", callback_data=f"e:{mid}:when"),
        ],
        [
            InlineKeyboardButton("📍 Место", callback_data=f"e:{mid}:place"),
            InlineKeyboardButton(
                "📌 Снять бронь" if meet["booked"] else "📌 Забронировали", callback_data=f"e:{mid}:book"
            ),
        ],
    ]
    if meet["poll_id"]:
        rows.append([InlineKeyboardButton("🏁 Выбрать день по голосованию", callback_data=f"e:{mid}:close")])
    else:
        rows.append([InlineKeyboardButton("🗳 Голосование за день", callback_data=f"e:{mid}:vote")])
    rows.append([InlineKeyboardButton("👤 Сменить организатора", callback_data=f"e:{mid}:org")])
    rows.append([InlineKeyboardButton("🚫 Отменить встречу", callback_data=f"e:{mid}:cancel?")])
    return f"Что меняем во встрече «{esc(meet['title'])}»?", InlineKeyboardMarkup(rows)


# --- date vote -----------------------------------------------------------------


def organizer_menu(conn: sqlite3.Connection, meet: dict, editor_id: int) -> tuple[str, InlineKeyboardMarkup]:
    """Pick the new organizer among those who answered (coming first), or take it yourself."""
    mid = meet["id"]
    people = rsvps(conn, mid)
    rows = []
    for status in (GO, MAYBE, NO):
        for user_id, name in people[status]:
            if user_id != meet["organizer_id"]:
                rows.append(
                    [
                        InlineKeyboardButton(
                            f"{RSVP_LABELS[status].split()[0]} {name}", callback_data=f"o:{mid}:{user_id}"
                        )
                    ]
                )
    if editor_id != meet["organizer_id"]:
        rows.append([InlineKeyboardButton("🙋 Я", callback_data=f"o:{mid}:{editor_id}")])
    rows.append([InlineKeyboardButton("↩️ Назад", callback_data=f"e:{mid}:back")])
    text = f"👤 Кто организатор встречи «{esc(meet['title'])}»? Сейчас: {esc(meet['organizer_name'])}."
    if len(rows) == 1:
        text += "\n\nВыбрать пока не из кого: в списке появятся те, кто отметился в карточке."
    else:
        text += "\n\nВ списке — те, кто отметился в карточке."
    return text, InlineKeyboardMarkup(rows)


def set_organizer(conn: sqlite3.Connection, meet_id: int, user_id: int, editor: tuple[int, str]) -> str | None:
    """Make someone the organizer; returns their name, or None if they aren't known for this meetup."""
    row = conn.execute("SELECT name FROM rsvps WHERE meet_id = ? AND user_id = ?", (meet_id, user_id)).fetchone()
    name = row[0] if row else (editor[1] if user_id == editor[0] else None)
    if name is None:
        return None
    conn.execute("UPDATE meets SET organizer_id = ?, organizer_name = ? WHERE id = ?", (user_id, name, meet_id))
    return name


def vote_dates(today: dt.date) -> list[dt.date]:
    return [today + dt.timedelta(days=i) for i in range(1, VOTE_DAYS + 1)]


def record_vote(conn: sqlite3.Connection, poll_id: str, user_id: int, name: str, options: list[int]) -> None:
    if options:
        conn.execute(
            """INSERT INTO votes (poll_id, user_id, name, options) VALUES (?, ?, ?, ?)
               ON CONFLICT (poll_id, user_id) DO UPDATE SET name = excluded.name, options = excluded.options""",
            (poll_id, user_id, name, ",".join(map(str, options))),
        )
    else:  # vote retracted
        conn.execute("DELETE FROM votes WHERE poll_id = ? AND user_id = ?", (poll_id, user_id))


def best_day(conn: sqlite3.Connection, meet: dict) -> tuple[dt.date, int] | None:
    """The day most people can make (the earliest on a tie) and how many; None if nobody picked a day."""
    dates = [dt.date.fromisoformat(d) for d in meet["poll_dates"].split(",")]
    counts = [0] * len(dates)
    for (options,) in conn.execute("SELECT options FROM votes WHERE poll_id = ?", (meet["poll_id"],)):
        for option in map(int, options.split(",")):
            if option < len(dates):
                counts[option] += 1
    best = max(range(len(dates)), key=lambda i: (counts[i], -i))
    return (dates[best], counts[best]) if counts[best] else None


# --- reminders -----------------------------------------------------------------


def due_reminders(conn: sqlite3.Connection, now: dt.datetime) -> list[tuple[int, str, str]]:
    """(meet_id, kind, text) for reminders due now: "day" — the evening before, "soon" — two hours before."""
    out = []
    for (meet_id,) in conn.execute("SELECT id FROM meets WHERE status = 'active' AND date IS NOT NULL").fetchall():
        meet = get_meet(conn, meet_id)
        people = rsvps(conn, meet_id)
        who = people[GO] + people[MAYBE]
        tags = ", ".join(mention(u, n) for u, n in who)
        title = f"«{esc(meet['title'])}»"
        place = f"\n📍 {place_html(meet['place'])}" if meet["place"] else ""
        if (
            meet["date"] == now.date() + dt.timedelta(days=1)
            and now.time() >= REMIND_DAY_BEFORE_AT
            and not meet["reminded_day"]
        ):
            text = f"⏰ Завтра {title}" + (f" в {meet['time']:%H:%M}" if meet["time"] else "") + "!" + place
            if tags:
                text += f"\n\nЖдём: {tags}"
            if not meet["booked"]:
                text += "\n\n📌 Бронь пока не отмечена."
            out.append((meet_id, "day", text))
        if meet["time"]:
            start = dt.datetime.combine(meet["date"], meet["time"], TZ)
            if start - REMIND_SOON <= now < start and not meet["reminded_soon"]:
                text = (
                    f"🏃 Через {max(1, round((start - now).total_seconds() / 3600))} ч. {title} в {meet['time']:%H:%M}!"
                    + place
                )
                if tags:
                    text += f"\n\n{tags}"
                out.append((meet_id, "soon", text))
    return out


def mark_reminded(conn: sqlite3.Connection, meet_id: int, kind: str, now: dt.datetime) -> None:
    column = "reminded_day" if kind == "day" else "reminded_soon"
    conn.execute(f"UPDATE meets SET {column} = ? WHERE id = ?", (now.isoformat(timespec="minutes"), meet_id))


def finished_meets(conn: sqlite3.Connection, today: dt.date) -> list[int]:
    """Active meetups whose day has passed: their cards are closed."""
    return [
        row[0]
        for row in conn.execute(
            "SELECT id FROM meets WHERE status = 'active' AND date IS NOT NULL AND date < ?", (today.isoformat(),)
        )
    ]


def upcoming_text(conn: sqlite3.Connection, chat_id: int) -> str:
    rows = conn.execute(
        "SELECT id FROM meets WHERE chat_id = ? AND status = 'active' ORDER BY date IS NULL, date, time, id", (chat_id,)
    ).fetchall()
    if not rows:
        return "Встреч пока нет. Создайте: /meet Шашлыки"
    lines = ["📅 Ближайшие встречи", ""]
    for (meet_id,) in rows[:MAX_ACTIVE]:  # a Telegram message holds 4096 characters
        meet = get_meet(conn, meet_id)
        going = len(rsvps(conn, meet_id)[GO])
        title = esc(meet["title"])
        if meet["message_id"] and str(chat_id).startswith("-100"):
            title = f'<a href="https://t.me/c/{str(chat_id)[4:]}/{meet["message_id"]}">{title}</a>'
        lines.append(f"• {title} — {when_text(meet['date'], meet['time'], bool(meet['poll_id']))}, идут: {going}")
    if len(rows) > MAX_ACTIVE:
        lines.append(f"…и ещё {len(rows) - MAX_ACTIVE}")
    return "\n".join(lines)


def active_count(conn: sqlite3.Connection, chat_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM meets WHERE chat_id = ? AND status = 'active'", (chat_id,)).fetchone()[0]


# --- telegram ------------------------------------------------------------------


def is_group(update: Update) -> bool:
    return update.effective_chat.type in (ChatType.GROUP, ChatType.SUPERGROUP)


def sender_of(message) -> tuple[int, str] | None:
    """Who wrote a message; the group's anonymous admins are the group itself; bots are nobody."""
    if message.sender_chat:
        return message.sender_chat.id, message.sender_chat.title or "Админ группы"
    if message.from_user and not message.from_user.is_bot:
        return message.from_user.id, message.from_user.full_name
    return None


def ignored(update: Update, reason: str) -> None:
    """Trace a group update the bot did nothing with (no message text: only ids and the reason)."""
    message, chat = update.effective_message, update.effective_chat
    log.info("ignored: chat=%s message=%s reason=%s", chat.id, message.message_id if message else None, reason)


def author(update: Update) -> tuple[int, str]:
    return sender_of(update.effective_message) or (update.effective_user.id, update.effective_user.full_name)


def initiator(update: Update) -> tuple[int, str]:
    """The organizer of a meetup started from chat: whoever wrote the replied message, else whoever asked."""
    original = update.effective_message.reply_to_message
    return (sender_of(original) if original else None) or author(update)


async def refresh_card(context: ContextTypes.DEFAULT_TYPE, meet_id: int) -> None:
    with db() as conn:
        meet = get_meet(conn, meet_id)
        text = card_text(conn, meet)
    if not meet["message_id"]:
        return
    try:
        await context.bot.edit_message_text(
            text,
            meet["chat_id"],
            meet["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=card_markup(meet, context.bot.username),
            link_preview_options=NO_PREVIEW,
        )
    except BadRequest as e:
        if "not modified" not in str(e):
            log.warning("card %s: %s", meet_id, e)
    except TelegramError as e:
        log.warning("card %s: %s", meet_id, e)


async def is_admin(bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramError:
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)


async def can_edit(bot, meet: dict, user_id: int) -> bool:
    return user_id == meet["organizer_id"] or await is_admin(bot, meet["chat_id"], user_id)


# A custom Telegram client can send any callback data from any message of the bot it can see, so a button's
# meet id is trusted only together with where the button was tapped.


def on_card(query, meet: dict) -> bool:
    """The button was tapped under this meetup's own card."""
    message = query.message
    return message is not None and message.chat.id == meet["chat_id"] and message.message_id == meet["message_id"]


def in_private(query) -> bool:
    """Edit menus live only in the private chat with the bot."""
    return query.message is not None and query.message.chat.type == ChatType.PRIVATE


async def may_pin(bot, chat_id: int, user_id: int) -> bool:
    """The bot pins a card only for someone who could pin it themselves: an admin, or anyone where members may pin."""
    if user_id == chat_id or await is_admin(bot, chat_id, user_id):  # chat_id: an anonymous admin
        return True
    try:
        chat = await bot.get_chat(chat_id)
    except TelegramError:
        return False
    return bool(chat.permissions and chat.permissions.can_pin_messages)


_started: dict[tuple[int, int, str], deque] = defaultdict(deque)


def start_attempts(chat_id: int, user_id: int, now: float | None = None, kind: str = "meet") -> int:
    """Count an attempt to start a meetup; returns how many this person made here in the last CREATE_WINDOW seconds,
    this one included. Refused ones count too, so a flood stays refused; only CREATE_LIMIT + 2 are kept, enough to tell
    the first refusal (CREATE_LIMIT + 1) from the rest."""
    now = monotonic() if now is None else now
    stamps = _started[(chat_id, user_id, kind)]
    while stamps and now - stamps[0] > CREATE_WINDOW:
        stamps.popleft()
    if len(stamps) <= CREATE_LIMIT + 1:
        stamps.append(now)
    return len(stamps)


async def may_create(update: Update) -> bool:
    """A new meetup is refused when its requester starts them too fast, or the chat has MAX_ACTIVE already."""
    message, chat_id = update.effective_message, update.effective_chat.id
    attempts = start_attempts(chat_id, author(update)[0])
    if attempts > CREATE_LIMIT:
        if attempts == CREATE_LIMIT + 1:  # said once; the rest of a flood is dropped silently
            await message.reply_text(TOO_FAST)
        ignored(update, "too many meetups started in a row")
        return False
    with db() as conn:
        full = active_count(conn, chat_id) >= MAX_ACTIVE
    if full:
        await message.reply_text(TOO_MANY.format(n=MAX_ACTIVE))
        ignored(update, "too many active meetups in the chat")
        return False
    return True


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_group(update):
        if not context.args:
            await update.effective_message.reply_text(GROUP_HELP.format(bot=context.bot.username))
        return
    arg = context.args[0] if context.args else ""
    if m := re.fullmatch(r"m([0-9]{1,18})", arg):
        await open_editor(update, context, int(m[1]))
        return
    add = InlineKeyboardMarkup(
        [[InlineKeyboardButton("➕ Добавить в группу", url=f"https://t.me/{context.bot.username}?startgroup=add")]]
    )
    await update.effective_message.reply_text(PRIVATE_HELP, reply_markup=add)


async def post_meet(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    title: str,
    organizer: tuple[int, str],
    when: tuple[dt.date | None, dt.time | None] | None = None,
    reply_to: int | None = None,
    via: str = "command",
    requester: int | None = None,
) -> int:
    """Create a meetup, post its card (under the message it came from) and pin it if the requester may pin."""
    organizer_id, organizer_name = organizer
    with db() as conn:
        meet_id = create_meet(conn, chat_id, title, organizer_id, organizer_name)
        if when:
            set_when(conn, meet_id, *when)
        if organizer_id > 0:  # the organizer is a real person: count them in
            set_rsvp(conn, meet_id, organizer_id, organizer_name, GO)
        meet = get_meet(conn, meet_id)
        text = card_text(conn, meet)
    message = await context.bot.send_message(
        chat_id,
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=card_markup(meet, context.bot.username),
        link_preview_options=NO_PREVIEW,
        reply_to_message_id=reply_to,
    )
    with db() as conn:
        conn.execute("UPDATE meets SET message_id = ? WHERE id = ?", (message.message_id, meet_id))
    pinned = requester is not None and await may_pin(context.bot, chat_id, requester)
    if pinned:
        try:
            await context.bot.pin_chat_message(chat_id, message.message_id, disable_notification=True)
        except TelegramError as e:
            pinned = False
            log.info("pin failed: chat=%s meet=%s: %s", chat_id, meet_id, e)
    log.info(
        "meet created: id=%s chat=%s via=%s organizer=%s pinned=%s dated=%s",
        meet_id,
        chat_id,
        via,
        organizer_id,
        pinned,
        bool(when and when[0]),
    )
    return meet_id


def from_chat_talk(own: str, original: str | None, today: dt.date) -> tuple[str, tuple | None]:
    """Title and day/time for a meetup started from chat: the replied message if any, else the text after the mention."""
    title = meet_title(original or "") or meet_title(own)
    when = parse_when(f"{original or ''} {own}", today, strict=False)
    return title, when


MENTION_HINT = (
    "Чтобы создать встречу, ответьте на сообщение о ней и отметьте меня, или напишите: @{bot} Шашлыки в сб 18:00"
)


async def meet_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_group(update):
        await update.effective_message.reply_text("Встречу создают в группе: напишите там /meet Шашлыки")
        return
    if not await may_create(update):
        return
    message = update.effective_message
    original = message.reply_to_message
    source = (original.text or original.caption) if original else None
    title, when = from_chat_talk(" ".join(context.args), source, dt.datetime.now(TZ).date())
    await post_meet(
        context,
        update.effective_chat.id,
        title or "Встреча",
        initiator(update),
        when,
        original.message_id if source else None,
        "command",
        author(update)[0],
    )


PLACE_HINT = (
    "Чтобы указать место, ответьте на карточку встречи ссылкой или адресом, "
    "или напишите: @{bot} Место https://go.2gis.com/... — это работает, когда в чате одна активная встреча."
)
NO_MEETS = "Сначала нужна встреча: " + MENTION_HINT[0].lower() + MENTION_HINT[1:]
WHICH_MEET = "📍 Для какой встречи это место?\n{place}\nИли ответьте им на нужную карточку."


async def may_edit(bot, meet: dict, user_id: int) -> bool:
    """Who may change a card: its organizer, an admin, or the group itself (an anonymous admin writes as the chat)."""
    return user_id == meet["chat_id"] or await can_edit(bot, meet, user_id)


def add_offer(conn: sqlite3.Connection, chat_id: int, meet_id: int | None, who: tuple[int, str], place: str) -> int:
    offer_id = conn.execute(
        "INSERT INTO place_offers (chat_id, meet_id, author_id, author_name, place) VALUES (?, ?, ?, ?, ?)",
        (chat_id, meet_id, who[0], who[1], place[:MAX_PLACE]),
    ).lastrowid
    conn.execute(
        "DELETE FROM place_offers WHERE chat_id = ? AND id NOT IN "
        "(SELECT id FROM place_offers WHERE chat_id = ? ORDER BY id DESC LIMIT ?)",
        (chat_id, chat_id, MAX_OFFERS),
    )
    return offer_id


def get_offer(conn: sqlite3.Connection, offer_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, chat_id, meet_id, author_id, author_name, place FROM place_offers WHERE id = ?", (offer_id,)
    ).fetchone()
    return (
        dict(zip(("id", "chat_id", "meet_id", "author_id", "author_name", "place"), row, strict=True)) if row else None
    )


def suggest_place_text(meet: dict, name: str, place: str) -> str:
    return (
        f"💡 {esc(name)} предлагает место: {place_html(place)}.\n"
        f"Организатор ({esc(meet['organizer_name'])}) может принять."
    )


async def put_place(context, meet: dict, who: tuple[int, str], place: str, say) -> None:
    """Set the place when who may edit the card, else post a suggestion to accept. say(text, **kw) answers."""
    fmt = dict(parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW)
    if await may_edit(context.bot, meet, who[0]):
        place = await named_place(place)
        with db() as conn:
            conn.execute("UPDATE meets SET place = ? WHERE id = ?", (place[:MAX_PLACE], meet["id"]))
        await refresh_card(context, meet["id"])
        await say(f"📍 Записал место: {place_html(place[:MAX_PLACE])}", **fmt)
        return
    if start_attempts(meet["chat_id"], who[0], kind="place") > CREATE_LIMIT:
        log.info("place suggestion dropped: chat=%s too many in a row", meet["chat_id"])
        return
    with db() as conn:
        offer_id = add_offer(conn, meet["chat_id"], meet["id"], who, place)
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Принять", callback_data=f"p:{offer_id}")]])
    await say(suggest_place_text(meet, who[1], place), reply_markup=markup, **fmt)


async def place_by_mention(update: Update, context: ContextTypes.DEFAULT_TYPE, own: str, original) -> None:
    """ "@bot Место ..." sets the place of the chat's only active meetup, or asks which one; never starts a meetup."""
    message, chat = update.effective_message, update.effective_chat
    who = sender_of(message)
    if not who:
        ignored(update, "place request from a bot")
        return
    place = place_of(message, context.bot.username) or (place_of(original) if original else None)
    if not place:
        await message.reply_text(PLACE_HINT.format(bot=context.bot.username))
        ignored(update, "place request without a place: hint sent")
        return
    with db() as conn:
        rows = conn.execute(
            "SELECT id FROM meets WHERE chat_id = ? AND status = 'active' ORDER BY id DESC", (chat.id,)
        ).fetchall()
        meets = [get_meet(conn, r[0]) for r in rows]
    log.info("place request: chat=%s active=%s", chat.id, len(meets))
    if not meets:
        await message.reply_text(NO_MEETS.format(bot=context.bot.username))
        return
    if len(meets) == 1:
        await put_place(context, meets[0], who, place, message.reply_text)
        return
    if start_attempts(chat.id, who[0], kind="place") > CREATE_LIMIT:
        ignored(update, "too many place requests in a row")
        return
    with db() as conn:
        offer_id = add_offer(conn, chat.id, None, who, place)
    buttons = [
        [InlineKeyboardButton(m["title"][:40], callback_data=f"q:{offer_id}:{m['id']}")] for m in meets[:MAX_CHOICES]
    ]
    await message.reply_text(
        WHICH_MEET.format(place=place_html(place)),
        parse_mode=ParseMode.HTML,
        link_preview_options=NO_PREVIEW,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def on_mention(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ "@bot" in a reply to a message about a get-together (or followed by its name) starts a meetup."""
    message = update.effective_message
    text = message.text or message.caption or ""
    mention_tag = f"@{context.bot.username}".lower()
    if mention_tag not in text.lower():
        ignored(update, "mention of someone else")
        return
    original = message.reply_to_message
    if original and original.from_user and original.from_user.id == context.bot.id:
        ignored(update, "mention in a reply to my message (on_card_reply handles it)")
        return  # a reply to one of my messages is handled by on_card_reply
    source = (original.text or original.caption) if original else None
    own = re.sub(re.escape(mention_tag), "", text, flags=re.IGNORECASE)
    if PLACE_PREFIX.match(own):  # "Место ..." is about a place, never the title of a new meetup
        await place_by_mention(update, context, own, original)
        return
    log.info("mention: reply=%s, own_text=%s", original is not None, bool(own.strip()))
    title, when = from_chat_talk(own, source, dt.datetime.now(TZ).date())
    if not title:
        await message.reply_text(MENTION_HINT.format(bot=context.bot.username))
        ignored(update, "mention without a title: hint sent")
        return
    if not await may_create(update):
        return
    reply_to = original.message_id if source else message.message_id
    await post_meet(
        context, update.effective_chat.id, title, initiator(update), when, reply_to, "mention", author(update)[0]
    )


async def meets_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_group(update):
        await update.effective_message.reply_text(PRIVATE_HELP)
        return
    with db() as conn:
        text = upcoming_text(conn, update.effective_chat.id)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW)


async def rsvp_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meet_id, status = query.data.split(":")
    user = query.from_user
    with db() as conn:
        meet = get_meet(conn, int(meet_id))
        if not meet or meet["status"] != "active" or status not in RSVP_LABELS or not on_card(query, meet):
            await query.answer(STALE)
            return
        new = set_rsvp(conn, meet["id"], user.id, user.full_name, status)
    await query.answer(f"Отметил: {RSVP_LABELS[new]}" if new else "Убрал отметку")
    await refresh_card(context, meet["id"])


async def open_editor(update: Update, context: ContextTypes.DEFAULT_TYPE, meet_id: int) -> None:
    user = update.effective_user
    with db() as conn:
        meet = get_meet(conn, meet_id)
        conn.execute("DELETE FROM editing WHERE user_id = ?", (user.id,))
    if not meet or meet["status"] != "active":
        await update.effective_message.reply_text(STALE)
        return
    if not await can_edit(context.bot, meet, user.id):
        await update.effective_message.reply_text(NOT_ALLOWED)
        return
    text, markup = edit_menu(meet)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def edit_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meet_id, action = query.data.split(":")
    user = query.from_user
    with db() as conn:
        meet = get_meet(conn, int(meet_id))
    if not meet or meet["status"] != "active":
        await query.answer(STALE, show_alert=True)
        return
    if not in_private(query):
        await query.answer(PRIVATE_ONLY, show_alert=True)
        return
    if not await can_edit(context.bot, meet, user.id):
        await query.answer(NOT_ALLOWED, show_alert=True)
        return
    mid = meet["id"]

    if action in ("title", "when", "place", "booking"):
        with db() as conn:
            conn.execute(
                "INSERT INTO editing (user_id, meet_id, field) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET meet_id = excluded.meet_id, field = excluded.field",
                (user.id, mid, action),
            )
        buttons = [[InlineKeyboardButton("Без деталей", callback_data=f"e:{mid}:back")]] if action == "booking" else []
        buttons.append([InlineKeyboardButton("↩️ Назад", callback_data=f"e:{mid}:back")])
        await query.answer()
        await query.edit_message_text(ASK[action], reply_markup=InlineKeyboardMarkup(buttons))
        return

    if action == "cancel?":
        await query.answer()
        await query.edit_message_text(
            f"Отменить встречу «{esc(meet['title'])}»? Карточка в группе останется с пометкой «Отменена».",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("🚫 Да, отменить", callback_data=f"e:{mid}:cancel"),
                        InlineKeyboardButton("↩️ Нет", callback_data=f"e:{mid}:back"),
                    ]
                ]
            ),
        )
        return

    note = None
    with db() as conn:
        conn.execute("DELETE FROM editing WHERE user_id = ?", (user.id,))
        if action == "book":
            conn.execute("UPDATE meets SET booked = 1 - booked, booking_note = NULL WHERE id = ?", (mid,))
            if not meet["booked"]:  # just booked: offer to add details
                conn.execute("INSERT INTO editing (user_id, meet_id, field) VALUES (?, ?, 'booking')", (user.id, mid))
            note = "Бронь снята"
        elif action == "org":
            text, markup = organizer_menu(conn, meet, user.id)
        elif action == "cancel":
            conn.execute("UPDATE meets SET status = 'cancelled' WHERE id = ?", (mid,))
    if action == "org":
        await query.answer()
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
        return
    if action == "book" and not meet["booked"]:
        await query.answer("📌 Отметил бронь")
        await refresh_card(context, mid)
        await query.edit_message_text(
            ASK["booking"],
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Без деталей", callback_data=f"e:{mid}:back")]]),
        )
        return
    if action == "cancel":
        await query.answer("Встреча отменена")
        await query.edit_message_text("🚫 Встреча отменена.")
        await refresh_card(context, mid)
        with contextlib.suppress(TelegramError):
            await context.bot.unpin_chat_message(meet["chat_id"], meet["message_id"])
        if meet["poll_message_id"]:
            with contextlib.suppress(TelegramError):
                await context.bot.stop_poll(meet["chat_id"], meet["poll_message_id"])
        return
    if action == "vote":
        dates = vote_dates(dt.datetime.now(TZ).date())
        try:
            poll = await context.bot.send_poll(
                meet["chat_id"],
                f"🗳 {meet['title']}: когда собираемся? Отметьте все дни, когда можете"[:300],
                [human_date(d) for d in dates] + [CANT],
                is_anonymous=False,
                allows_multiple_answers=True,
                reply_to_message_id=meet["message_id"],
                protect_content=True,  # a forwarded poll is the same poll: votes from other chats would count
            )
        except TelegramError as e:
            log.warning("poll failed: meet=%s: %s", mid, e)
            await query.answer("Не получилось создать опрос в группе. Попробуйте позже.", show_alert=True)
            return
        with db() as conn:
            conn.execute(
                "UPDATE meets SET poll_id = ?, poll_message_id = ?, poll_dates = ? WHERE id = ?",
                (poll.poll.id, poll.message_id, ",".join(d.isoformat() for d in dates), mid),
            )
        note = "🗳 Опрос в группе. Когда проголосуют, нажмите «Выбрать день»"
    if action == "close":
        with db() as conn:
            result = best_day(conn, meet)
            if result:
                set_when(conn, mid, result[0], None)
            conn.execute("UPDATE meets SET poll_id = NULL WHERE id = ?", (mid,))
        with contextlib.suppress(TelegramError):
            await context.bot.stop_poll(meet["chat_id"], meet["poll_message_id"])
        if result:
            note = f"Выбран {human_date(result[0])}: могут {result[1]}"
            with contextlib.suppress(TelegramError):
                await context.bot.send_message(
                    meet["chat_id"],
                    f"🏁 «{esc(meet['title'])}»: собираемся {human_date(result[0])}! Отметьтесь в карточке ✅",
                    parse_mode=ParseMode.HTML,
                    reply_to_message_id=meet["message_id"],
                )
        else:
            note = "Никто не выбрал день. Назначьте вручную: 🕖 Когда"
    await query.answer(note)
    await refresh_card(context, mid)
    with db() as conn:
        meet = get_meet(conn, mid)
    text, markup = edit_menu(meet)
    if note:
        text = f"{esc(note)}\n\n{text}"
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def apply_edit(conn: sqlite3.Connection, meet_id: int, field: str, text: str, today: dt.date) -> str | None:
    """Save a typed value; return an error to show, or None when saved."""
    text = text.strip()
    if field == "title":
        if not text:
            return "Название пустое. Напишите ещё раз."
        conn.execute("UPDATE meets SET title = ? WHERE id = ?", (text[:MAX_TITLE], meet_id))
    elif field == "when":
        parsed = parse_when(text, today)
        if not parsed:
            return "Не понял 🤔\n\n" + ASK["when"]
        date, time = parsed
        if date and date < today:
            return "Этот день уже прошёл. Напишите другой."
        set_when(conn, meet_id, date, time)
    elif field == "place":
        conn.execute("UPDATE meets SET place = ? WHERE id = ?", (text[:MAX_PLACE], meet_id))
    elif field == "booking":
        conn.execute("UPDATE meets SET booked = 1, booking_note = ? WHERE id = ?", (text[:MAX_NOTE], meet_id))
    return None


async def private_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = update.effective_message, update.effective_user
    with db() as conn:
        row = conn.execute("SELECT meet_id, field FROM editing WHERE user_id = ?", (user.id,)).fetchone()
    if not row:
        await message.reply_text("Чтобы изменить встречу, нажмите «✏️ Изменить» под её карточкой в группе.")
        return
    meet_id, field = row
    if message.location:
        if field != "place":
            await message.reply_text("Геолокация подходит только для места.")
            return
        text = geo_place(message.location)
    else:
        text = message.text or ""
    if field == "place":
        text = await named_place(text)
    with db() as conn:
        meet = get_meet(conn, meet_id)
        if not meet or meet["status"] != "active" or not await can_edit(context.bot, meet, user.id):
            conn.execute("DELETE FROM editing WHERE user_id = ?", (user.id,))
            await message.reply_text("Эту встречу уже нельзя изменить.")
            return
        error = apply_edit(conn, meet_id, field, text, dt.datetime.now(TZ).date())
        if not error:
            conn.execute("DELETE FROM editing WHERE user_id = ?", (user.id,))
            meet = get_meet(conn, meet_id)
    if error:
        await message.reply_text(error)
        return
    await refresh_card(context, meet_id)
    menu, markup = edit_menu(meet)
    await message.reply_text(
        f"✅ Сохранил, карточка в группе обновилась.\n\n{menu}", parse_mode=ParseMode.HTML, reply_markup=markup
    )


async def back_or_edit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meet_id, action = query.data.split(":")
    if action != "back":
        await edit_button(update, context)
        return
    with db() as conn:
        conn.execute("DELETE FROM editing WHERE user_id = ?", (query.from_user.id,))
        meet = get_meet(conn, int(meet_id))
    if not meet or meet["status"] != "active":
        await query.answer()
        return
    if not in_private(query):
        await query.answer(PRIVATE_ONLY, show_alert=True)
        return
    if not await can_edit(context.bot, meet, query.from_user.id):
        await query.answer(NOT_ALLOWED, show_alert=True)
        return
    await query.answer()
    text, markup = edit_menu(meet)
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def meet_by_card(conn: sqlite3.Connection, chat_id: int, message_id: int) -> dict | None:
    row = conn.execute("SELECT id FROM meets WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)).fetchone()
    return get_meet(conn, row[0]) if row else None


def when_code(date: dt.date | None, time: dt.time | None) -> str:
    """Day and time packed into callback data: 20261216-1900, with "-" for a missing part."""
    return f"{date:%Y%m%d}" if date else "-", f"{time:%H%M}" if time else "-"


async def reply_to_bot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A reply to one of my non-card messages (the intro, /help): the text is a meetup request, like /meet or a mention."""
    message = update.effective_message
    who = sender_of(message)
    if not who:
        ignored(update, "reply to my message from a bot")
        return
    text = re.sub(re.escape(f"@{context.bot.username}"), "", message.text or "", flags=re.IGNORECASE)
    title, when = from_chat_talk(text, None, dt.datetime.now(TZ).date())
    if not title:
        await message.reply_text(REPLY_HINT.format(bot=context.bot.username))
        ignored(update, "reply to my message without a title: hint sent")
        return
    if not await may_create(update):
        return
    await post_meet(
        context, update.effective_chat.id, title, initiator(update), when, message.message_id, "reply", who[0]
    )


async def on_card_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A reply to a meetup card naming a day, a time or a place: the organizer's (or an admin's, or the group's)
    sets it, anyone else's is a suggestion.

    A reply to any other message of mine is a meetup request (see reply_to_bot)."""
    message, chat = update.effective_message, update.effective_chat
    original = message.reply_to_message
    if not original or not original.from_user or original.from_user.id != context.bot.id:
        ignored(update, "reply to someone else's message")
        return
    with db() as conn:
        meet = meet_by_card(conn, chat.id, original.message_id)
    if not meet:
        if not message.text:
            ignored(update, "location in reply to a message that is not a card")
            return
        parent = getattr(original, "reply_to_message", None)
        if parent:
            with db() as conn:
                if meet_by_card(conn, chat.id, parent.message_id):  # a reminder under a card, not the intro
                    ignored(update, "reply to a reminder")
                    return
        await reply_to_bot(update, context)
        return
    if meet["status"] != "active":
        ignored(update, f"reply to a {meet['status']} card")
        return
    today = dt.datetime.now(TZ).date()
    when = parse_when(message.text or "", today, strict=False)
    place = place_of(message, context.bot.username)
    if not when and not place:
        ignored(update, "reply to a card without a day, time or place")
        return
    who = sender_of(message)
    if not who:
        ignored(update, "reply to a card from a bot")
        return
    fmt = dict(parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW)
    if await may_edit(context.bot, meet, who[0]):
        done = []
        if place:
            place = await named_place(place)
        with db() as conn:
            if when:
                set_when(conn, meet["id"], *when)
            if place:
                conn.execute("UPDATE meets SET place = ? WHERE id = ?", (place[:MAX_PLACE], meet["id"]))
            meet = get_meet(conn, meet["id"])
        await refresh_card(context, meet["id"])
        if when:
            done.append(f"🕖 Записал: {when_text(meet['date'], meet['time'], False)}")
        if place:
            done.append(f"📍 Записал место: {place_html(meet['place'])}")
        await message.reply_text("\n".join(done), **fmt)
        return
    if when:
        date, time = when
        day_code, time_code = when_code(date, time)
        shown = when_text(date, time, False) if date else f"в {time:%H:%M}"
        await message.reply_text(
            f"💡 {esc(who[1])} предлагает: {shown}.\nОрганизатор ({esc(meet['organizer_name'])}) может принять.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("✅ Принять", callback_data=f"w:{meet['id']}:{day_code}:{time_code}")]]
            ),
        )
    if place:
        await put_place(context, meet, who, place, message.reply_text)


async def accept_when(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meet_id, day_code, time_code = query.data.split(":")
    with db() as conn:
        meet = get_meet(conn, int(meet_id))
    message = query.message
    if not meet or meet["status"] != "active" or message is None or message.chat.id != meet["chat_id"]:
        await query.answer(STALE, show_alert=True)
        return
    if not await can_edit(context.bot, meet, query.from_user.id):
        await query.answer("Принять может организатор или админ группы.", show_alert=True)
        return
    try:
        date = dt.datetime.strptime(day_code, "%Y%m%d").date() if day_code != "-" else None
        time = dt.datetime.strptime(time_code, "%H%M").time() if time_code != "-" else None
    except ValueError:
        await query.answer(STALE, show_alert=True)
        return
    if date and date < dt.datetime.now(TZ).date():
        await query.answer("Этот день уже прошёл.", show_alert=True)
        return
    with db() as conn:
        set_when(conn, meet["id"], date, time)
        meet = get_meet(conn, meet["id"])
    await query.answer("Принято ✅")
    await refresh_card(context, meet["id"])
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(f"✅ Принято: {when_text(meet['date'], meet['time'], False)}")


async def accept_place(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    offer_id = int(query.data.split(":")[1])
    message = query.message
    with db() as conn:
        offer = get_offer(conn, offer_id)
        meet = get_meet(conn, offer["meet_id"]) if offer and offer["meet_id"] else None
    if not meet or meet["status"] != "active" or message is None or message.chat.id != offer["chat_id"]:
        await query.answer(STALE, show_alert=True)
        return
    if not await can_edit(context.bot, meet, query.from_user.id):
        await query.answer("Принять может организатор или админ группы.", show_alert=True)
        return
    place = await named_place(offer["place"])
    with db() as conn:
        conn.execute("UPDATE meets SET place = ? WHERE id = ?", (place, meet["id"]))
        conn.execute("DELETE FROM place_offers WHERE id = ?", (offer_id,))
    await query.answer("Принято ✅")
    await refresh_card(context, meet["id"])
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(
            f"✅ Принято место: {place_html(place)}",
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_PREVIEW,
        )


async def choose_meet_for_place(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A button under "which meetup is this place for?": the author (or an admin) picks one."""
    query = update.callback_query
    _, offer_id, meet_id = query.data.split(":")
    message = query.message
    with db() as conn:
        offer = get_offer(conn, int(offer_id))
        meet = get_meet(conn, int(meet_id))
    if (
        not offer
        or not meet
        or meet["status"] != "active"
        or message is None
        or not (message.chat.id == offer["chat_id"] == meet["chat_id"])
    ):
        await query.answer(STALE, show_alert=True)
        return
    user = query.from_user
    if user.id != offer["author_id"] and not await is_admin(context.bot, meet["chat_id"], user.id):
        await query.answer("Выбрать может тот, кто написал место, или админ.", show_alert=True)
        return
    await query.answer()
    who = (offer["author_id"], offer["author_name"])
    place = offer["place"]
    with db() as conn:
        conn.execute("DELETE FROM place_offers WHERE id = ?", (offer["id"],))

    async def say(text, **kw):
        with contextlib.suppress(BadRequest):
            await query.edit_message_text(text, **kw)

    await put_place(context, meet, who, place, say)


async def organizer_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meet_id, user_id = query.data.split(":")
    user = query.from_user
    with db() as conn:
        meet = get_meet(conn, int(meet_id))
    if not meet or meet["status"] != "active":
        await query.answer(STALE, show_alert=True)
        return
    if not in_private(query):
        await query.answer(PRIVATE_ONLY, show_alert=True)
        return
    if not await can_edit(context.bot, meet, user.id):
        await query.answer(NOT_ALLOWED, show_alert=True)
        return
    with db() as conn:
        name = set_organizer(conn, meet["id"], int(user_id), (user.id, user.full_name))
        meet = get_meet(conn, meet["id"])
    if not name:
        await query.answer("Этого человека нет среди отметившихся.", show_alert=True)
        return
    await query.answer(f"Организатор — {name}")
    await refresh_card(context, meet["id"])
    text, markup = edit_menu(meet)
    await query.edit_message_text(
        f"✅ Организатор теперь {esc(name)}.\n\n{text}", parse_mode=ParseMode.HTML, reply_markup=markup
    )


async def poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    answer = update.poll_answer
    voter = answer.user or answer.voter_chat
    if voter is None:
        return
    name = getattr(voter, "full_name", None) or getattr(voter, "title", None) or "Кто-то"
    with db() as conn:
        if conn.execute("SELECT 1 FROM meets WHERE poll_id = ?", (answer.poll_id,)).fetchone():
            record_vote(conn, answer.poll_id, voter.id, name, list(answer.option_ids))


async def membership(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    change = update.my_chat_member
    if change.chat.type == ChatType.PRIVATE:
        return
    gone = (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
    if change.old_chat_member.status in gone and change.new_chat_member.status not in gone:
        await context.bot.send_message(change.chat.id, GROUP_HELP.format(bot=context.bot.username))


async def migrate_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    old, new = (
        (message.chat_id, message.migrate_to_chat_id)
        if message.migrate_to_chat_id
        else (message.migrate_from_chat_id, message.chat_id)
    )
    with db() as conn:
        conn.execute("UPDATE meets SET chat_id = ? WHERE chat_id = ?", (new, old))


async def tick(context: ContextTypes.DEFAULT_TYPE) -> None:
    now = dt.datetime.now(TZ)
    with db() as conn:
        reminders = due_reminders(conn, now)
        finished = finished_meets(conn, now.date())
        for meet_id in finished:
            conn.execute("UPDATE meets SET status = 'done' WHERE id = ?", (meet_id,))
    for meet_id, kind, text in reminders:
        with db() as conn:
            meet = get_meet(conn, meet_id)
            mark_reminded(conn, meet_id, kind, now)  # marked even if sending fails, so it isn't retried every minute
        with contextlib.suppress(TelegramError):
            await context.bot.send_message(
                meet["chat_id"],
                text,
                parse_mode=ParseMode.HTML,
                reply_to_message_id=meet["message_id"],
                link_preview_options=NO_PREVIEW,
            )
    for meet_id in finished:
        await refresh_card(context, meet_id)
        with db() as conn:
            meet = get_meet(conn, meet_id)
        with contextlib.suppress(TelegramError):
            await context.bot.unpin_chat_message(meet["chat_id"], meet["message_id"])


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands(
        [
            BotCommand("meet", "Создать встречу: /meet Шашлыки"),
            BotCommand("meets", "Ближайшие встречи"),
            BotCommand("help", "Как пользоваться"),
        ],
        scope=BotCommandScopeAllGroupChats(),
    )
    await app.bot.set_my_commands([BotCommand("start", "Что я умею")], scope=BotCommandScopeAllPrivateChats())


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A handler or job failed: log it (ids only, no message text) so it reaches Sentry; don't leave a button spinning."""
    update_id = getattr(update, "update_id", None)
    if isinstance(context.error, NetworkError | Conflict):  # polling retries these by itself (Conflict: a deploy)
        log.warning("update %s: %s: %s", update_id, type(context.error).__name__, context.error)
        return
    log.error("update %s failed", update_id, exc_info=context.error)
    query = getattr(update, "callback_query", None)
    if query is not None:
        with contextlib.suppress(TelegramError):
            await query.answer("Что-то пошло не так. Попробуйте ещё раз.")


TOKEN_RE = re.compile(r"[0-9]{5,}:[A-Za-z0-9_-]{30,}")  # a bot token, also inside .../bot<TOKEN>/sendMessage


def scrub(value):
    """Mask bot tokens anywhere in an event or breadcrumb."""
    if isinstance(value, str):
        return TOKEN_RE.sub("[token]", value)
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v) for v in value]
    return value


def init_sentry() -> bool:
    """Error reporting is on only when SENTRY_DSN is set; log errors (on_error) reach Sentry as events.

    Nothing private leaves: the httpx integration is off (its breadcrumbs carry api.telegram.org/bot<TOKEN>/... URLs
    and request bodies with message texts), stack frame variables and user info aren't collected, tokens are masked.
    """
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        disabled_integrations=[HttpxIntegration()],
        # errors become events, the rest are breadcrumbs; no Sentry Logs (they'd carry every log line)
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR)],
        data_collection={"user_info": False, "http_bodies": [], "stack_frame_variables": False},
        before_send=lambda event, hint: scrub(event),
        before_breadcrumb=lambda crumb, hint: scrub(crumb),
        before_send_log=lambda record, hint: scrub(record),
    )
    return True


def main() -> None:
    init_sentry()
    connect().close()
    app = Application.builder().token(os.environ["TELEGRAM_BOT_TOKEN"]).post_init(post_init).build()
    app.add_handler(CommandHandler(["start", "help"], help_cmd))
    app.add_handler(CommandHandler("meet", meet_cmd))
    app.add_handler(CommandHandler("meets", meets_cmd))
    app.add_error_handler(on_error)
    # ids fit SQLite's 64-bit integers; ASCII digits only
    app.add_handler(CallbackQueryHandler(rsvp_button, pattern=r"^r:[0-9]{1,18}:[a-z]+$"))
    app.add_handler(CallbackQueryHandler(back_or_edit, pattern=r"^e:[0-9]{1,18}:[a-z?]+$"))
    app.add_handler(CallbackQueryHandler(organizer_button, pattern=r"^o:[0-9]{1,18}:-?[0-9]{1,18}$"))
    app.add_handler(CallbackQueryHandler(accept_when, pattern=r"^w:[0-9]{1,18}:([0-9]{8}|-):([0-9]{4}|-)$"))
    app.add_handler(CallbackQueryHandler(accept_place, pattern=r"^p:[0-9]{1,18}$"))
    app.add_handler(CallbackQueryHandler(choose_meet_for_place, pattern=r"^q:[0-9]{1,18}:[0-9]{1,18}$"))
    # replies to a card are looked at separately (group 1), so a reply that also mentions the bot reaches both
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & filters.REPLY & ((filters.TEXT & ~filters.COMMAND) | filters.LOCATION),
            on_card_reply,
        ),
        group=1,
    )
    app.add_handler(PollAnswerHandler(poll_answer))
    app.add_handler(
        MessageHandler(
            filters.ChatType.GROUPS & ~filters.COMMAND & (filters.Entity("mention") | filters.CaptionEntity("mention")),
            on_mention,
        )
    )
    app.add_handler(ChatMemberHandler(membership, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.StatusUpdate.MIGRATE, migrate_chat))
    app.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & (filters.TEXT | filters.LOCATION) & ~filters.COMMAND, private_text)
    )
    app.job_queue.run_repeating(tick, interval=60, first=5)
    app.run_polling(allowed_updates=["message", "callback_query", "poll_answer", "my_chat_member"])


if __name__ == "__main__":
    main()
