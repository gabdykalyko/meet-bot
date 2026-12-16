"""Plain-assert tests: .venv/bin/python tests/test_bot.py"""

import asyncio
import datetime as dt
import os
import sys
import tempfile
from types import SimpleNamespace as NS

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bot  # noqa: E402

bot.CREATE_LIMIT = 1000  # the flood limit is checked on its own below

TZ = bot.TZ
CHAT = -1003967920182
today = dt.date(2026, 12, 14)  # Monday
D = dt.date
T = dt.time

# --- parsing when
cases = {
    "пт 19:00": (D(2026, 12, 18), T(19, 0)),
    "Пятница в 19:30": (D(2026, 12, 18), T(19, 30)),
    "завтра 20:00": (D(2026, 12, 15), T(20, 0)),
    "завтра в 8 вечера": (D(2026, 12, 15), T(20, 0)),
    "сегодня в 21": (today, T(21, 0)),
    "20.12 19:30": (D(2026, 12, 20), T(19, 30)),
    "20.12": (D(2026, 12, 20), None),
    "20/12": (D(2026, 12, 20), None),
    "5.1": (D(2027, 1, 5), None),  # January is next year
    "20.12.2026 18:00": (D(2026, 12, 20), T(18, 0)),
    "19.30": (None, T(19, 30)),
    "19:00": (None, T(19, 0)),
    "20 декабря": (D(2026, 12, 20), None),
    "3 января в 18:00": (D(2027, 1, 3), T(18, 0)),
    "в субботу к 15:00": (D(2026, 12, 19), T(15, 0)),
    "пн": (today, None),
    "  ВС  ": (D(2026, 12, 20), None),
}
for text, want in cases.items():
    assert bot.parse_when(text, today) == want, (text, bot.parse_when(text, today))
for bad in ["", "когда-нибудь", "32.12", "25:00", "20", "шашлыки", "31 февраля"]:
    assert bot.parse_when(bad, today) is None, bad

# picked out of chat talk, ignoring other words; words that only look like days don't count
lenient = {
    "Го на шашлыки в субботу в 18:00?": (D(2026, 12, 19), T(18, 0)),
    "может завтра в кино": (D(2026, 12, 15), None),
    "чтобы среди недели собраться в 7 вечера": (None, T(19, 0)),
    "давно не виделись 10.12, надо повторить": None,  # a past day is not a plan
    "давайте соберёмся": None,
    "у меня 5 билетов": None,
}
for text, want in lenient.items():
    assert bot.parse_when(text, today, strict=False) == want, (text, bot.parse_when(text, today, strict=False))
assert bot.parse_when("Го на шашлыки в субботу", today) is None  # strict: "шашлыки" isn't a day

assert bot.meet_title("го на шашлыки в субботу?\nвторая строка") == "Го на шашлыки в субботу"
assert bot.meet_title("  @hokage_meet_bot   боулинг  ") == "Боулинг"
assert bot.meet_title("") == "" and bot.meet_title("@hokage_meet_bot") == ""
long = bot.meet_title("а " * 50)
assert len(long) <= 60 and long.endswith("…")

# --- words
assert bot.human_date(D(2026, 12, 18)) == "Пт, 18 декабря"
assert (
    bot.when_text(None, None, False) == "пока не назначено" and bot.when_text(None, None, True) == "🗳 голосуем за день"
)
assert bot.when_text(D(2026, 12, 18), T(19, 0), True) == "Пт, 18 декабря, 19:00"
assert bot.place_html(None) == "пока не выбрано" and bot.place_html("Del Papa <3>") == "Del Papa &lt;3&gt;"
assert bot.place_html("Del Papa https://2gis.kz/x") == '<a href="https://2gis.kz/x">Del Papa</a> (2GIS)'
assert bot.place_html("https://2gis.kz/x") == '<a href="https://2gis.kz/x">открыть в 2GIS</a>'
# a label can't hide where a link goes
assert (
    bot.place_html("Ресторан https://evil.example/login")
    == '<a href="https://evil.example/login">Ресторан</a> (evil.example)'
)
# known map services show their name, not the host; unknown sites keep the host
assert bot.place_html("https://go.2gis.com/evxeo") == '<a href="https://go.2gis.com/evxeo">открыть в 2GIS</a>'
assert bot.place_html("https://2gis.ru/almaty/x") == '<a href="https://2gis.ru/almaty/x">открыть в 2GIS</a>'
assert (
    bot.place_html("https://yandex.kz/maps/-/CCU")
    == '<a href="https://yandex.kz/maps/-/CCU">открыть в Яндекс Карты</a>'
)
assert bot.place_html("Кафе https://www.google.com/maps/place/x") == (
    '<a href="https://www.google.com/maps/place/x">Кафе</a> (Google Maps)'
)
assert (
    bot.place_html("https://maps.app.goo.gl/xyz") == '<a href="https://maps.app.goo.gl/xyz">открыть в Google Maps</a>'
)
assert bot.place_html("Пинта https://go.2gis.com/evxeo") == '<a href="https://go.2gis.com/evxeo">Пинта</a> (2GIS)'
assert bot.place_html("https://example.com/x") == '<a href="https://example.com/x">на карте</a> (example.com)'
# lookalikes and non-map pages of big sites are not "known services"
assert bot.place_html("https://2gis.kz.evil.example/x") == (
    '<a href="https://2gis.kz.evil.example/x">на карте</a> (2gis.kz.evil.example)'
)
assert bot.place_html("https://evil2gis.kz/x").endswith("(evil2gis.kz)")
assert bot.place_html("https://www.google.com/search?q=x").endswith("(www.google.com)")
assert bot.place_html("https://yandex.ru/").endswith("(yandex.ru)")
assert bot.place_html("https://waze.com/ul?q=x").endswith("(waze.com)")
# a venue name from a 2GIS page title
assert bot.title_name("<title>Пинта, паб, улица Абая, 1, Алматы — 2ГИС</title>") == "Пинта"
assert bot.title_name("<html><head><TITLE>\n Del &amp; Papa | 2GIS </TITLE>") == "Del & Papa"
assert bot.title_name("<title>2ГИС</title>") is None and bot.title_name("no title") is None
assert bot.title_name("<title>" + "я" * 100 + "</title>") is None and bot.title_name("<title>x <b>y</title>") is None
assert bot.is_2gis_url("https://go.2gis.com/x") and bot.is_2gis_url("https://2gis.kz/almaty")
assert not bot.is_2gis_url("http://2gis.kz/x") and not bot.is_2gis_url("https://evil.example/2gis.kz")
assert not bot.is_2gis_url("https://2gis.kz.evil.example/") and not bot.is_2gis_url("https://127.0.0.1/")
# a redirect out of 2GIS is not followed
try:
    bot._TwoGisOnly().redirect_request(NS(), None, 302, "Found", {}, "http://169.254.169.254/latest")
    raise AssertionError("followed a redirect out of 2GIS")
except bot.urllib.error.HTTPError:
    pass
# numbers too big for a date are not understood instead of crashing the handler
assert bot.parse_when("99999999999 декабря", today) is None
assert bot.parse_when("шашлыки 99999999999 декабря в 18:00", today, strict=False) == (None, T(18, 0))

# --- a meetup's life
conn = bot.connect()
conn.isolation_level = None
mid = bot.create_meet(conn, CHAT, "Шашлыки", 1, "Олег")
meet = bot.get_meet(conn, mid)
card = bot.card_text(conn, meet)
assert "📅 <b>Шашлыки</b>" in card and "Организатор: Олег" in card and "Когда: пока не назначено" in card
assert "Где: пока не выбрано" in card and "Бронь: пока нет" in card and "Идут (0): пока никто" in card

assert bot.set_rsvp(conn, mid, 1, "Олег", bot.GO) == bot.GO
assert bot.set_rsvp(conn, mid, 2, "Дима", bot.MAYBE) == bot.MAYBE
assert bot.set_rsvp(conn, mid, 3, "Ами", bot.NO) == bot.NO
assert bot.set_rsvp(conn, mid, 2, "Дима", bot.GO) == bot.GO  # changed his mind
assert bot.set_rsvp(conn, mid, 3, "Ами", bot.NO) is None  # tapped again: taken back
card = bot.card_text(conn, bot.get_meet(conn, mid))
assert "Идут (2): Олег, Дима" in card and "Может" not in card and "Не идут" not in card

assert bot.apply_edit(conn, mid, "when", "непонятно", today).startswith("Не понял")
assert "уже прошёл" in bot.apply_edit(conn, mid, "when", "10.12", today)
assert bot.apply_edit(conn, mid, "when", "19:00", today) is None  # time first, day later
assert bot.get_meet(conn, mid)["time"] == T(19, 0) and bot.get_meet(conn, mid)["date"] is None
assert bot.apply_edit(conn, mid, "when", "пт", today) is None
meet = bot.get_meet(conn, mid)
assert meet["date"] == D(2026, 12, 18) and meet["time"] == T(19, 0)
assert bot.apply_edit(conn, mid, "place", "Del Papa https://2gis.kz/x", today) is None
assert (
    bot.apply_edit(conn, mid, "title", "  ", today)
    and bot.apply_edit(conn, mid, "title", "Шашлыки у Олега", today) is None
)
assert bot.apply_edit(conn, mid, "booking", "столик на 8", today) is None
card = bot.card_text(conn, bot.get_meet(conn, mid))
assert (
    "<b>Шашлыки у Олега</b>" in card
    and "Когда: Пт, 18 декабря, 19:00" in card
    and '<a href="https://2gis.kz/x">Del Papa</a>' in card
)
assert "Бронь: ✅ есть — столик на 8" in card

# edit menu
text, markup = bot.edit_menu(bot.get_meet(conn, mid))
labels = [b.text for row in markup.inline_keyboard for b in row]
assert "📌 Снять бронь" in labels and "🗳 Голосование за день" in labels and "Шашлыки у Олега" in text
markup = bot.card_markup(bot.get_meet(conn, mid), "hokage_meet_bot")
assert [b.callback_data for b in markup.inline_keyboard[0]] == [f"r:{mid}:go", f"r:{mid}:maybe", f"r:{mid}:no"]
assert markup.inline_keyboard[1][0].url == f"https://t.me/hokage_meet_bot?start=m{mid}"

# --- reminders: the evening before at 19:00, then two hours before; each once
conn.execute("UPDATE meets SET booked = 0 WHERE id = ?", (mid,))
assert bot.due_reminders(conn, dt.datetime(2026, 12, 17, 18, 59, tzinfo=TZ)) == []
(rem,) = bot.due_reminders(conn, dt.datetime(2026, 12, 17, 19, 0, tzinfo=TZ))
assert (
    rem[1] == "day"
    and "⏰ Завтра «Шашлыки у Олега» в 19:00!" in rem[2]
    and "tg://user?id=1" in rem[2]
    and "Бронь пока не отмечена" in rem[2]
)
bot.mark_reminded(conn, mid, "day", dt.datetime(2026, 12, 17, 19, 0, tzinfo=TZ))
assert bot.due_reminders(conn, dt.datetime(2026, 12, 17, 19, 1, tzinfo=TZ)) == []
assert bot.due_reminders(conn, dt.datetime(2026, 12, 18, 16, 59, tzinfo=TZ)) == []
(rem,) = bot.due_reminders(conn, dt.datetime(2026, 12, 18, 17, 0, tzinfo=TZ))
assert rem[1] == "soon" and "Через 2 ч." in rem[2]
bot.mark_reminded(conn, mid, "soon", dt.datetime(2026, 12, 18, 17, 0, tzinfo=TZ))
assert bot.due_reminders(conn, dt.datetime(2026, 12, 18, 18, 0, tzinfo=TZ)) == []
# moving the meetup resets reminders
bot.set_when(conn, mid, D(2026, 12, 19), None)
assert bot.get_meet(conn, mid)["reminded_day"] is None
assert len(bot.due_reminders(conn, dt.datetime(2026, 12, 18, 19, 0, tzinfo=TZ))) == 1

# --- finished and listed
assert bot.finished_meets(conn, D(2026, 12, 19)) == [] and bot.finished_meets(conn, D(2026, 12, 20)) == [mid]
other = bot.create_meet(conn, CHAT, "Кино", -CHAT, "Герои БК")
listing = bot.upcoming_text(conn, CHAT)
assert listing.index("Шашлыки") < listing.index("Кино") and "идут: 2" in listing and "t.me/c/3967920182/" not in listing
conn.execute("UPDATE meets SET message_id = 42 WHERE id = ?", (mid,))
assert 'href="https://t.me/c/3967920182/42"' in bot.upcoming_text(conn, CHAT)
assert "Встреч пока нет" in bot.upcoming_text(conn, -1)

# --- vote for a day
conn.execute(
    "UPDATE meets SET poll_id = 'p', poll_dates = ? WHERE id = ?",
    (",".join(d.isoformat() for d in bot.vote_dates(today)), other),
)
meet = bot.get_meet(conn, other)
assert "голосуем за день" in bot.card_text(conn, meet)
assert bot.best_day(conn, meet) is None
bot.record_vote(conn, "p", 1, "Олег", [0, 4])
bot.record_vote(conn, "p", 2, "Дима", [4, 5])
bot.record_vote(conn, "p", 3, "Ами", [7])  # can't make it
assert bot.best_day(conn, meet) == (D(2026, 12, 19), 2)
bot.record_vote(conn, "p", 2, "Дима", [])  # retracted: tie, earliest wins
assert bot.best_day(conn, meet) == (D(2026, 12, 15), 1)
text, markup = bot.edit_menu(meet)
assert "🏁 Выбрать день по голосованию" in [b.text for row in markup.inline_keyboard for b in row]

# --- handlers with a fake Telegram


class FakeBot:
    username = "hokage_meet_bot"
    id = 4242

    def __init__(self):
        self.sent, self.edits, self.admins, self.replied_to, self.pins = [], [], set(), [], []
        self.members_may_pin = False

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))
        self.replied_to.append(kw.get("reply_to_message_id"))
        return NS(message_id=100 + len(self.sent))

    async def edit_message_text(self, text, chat_id, message_id, **kw):
        self.edits.append((chat_id, message_id, text, kw.get("reply_markup")))

    async def pin_chat_message(self, chat_id, message_id, **kw):
        self.pins.append(message_id)

    async def get_chat(self, chat_id):
        return NS(permissions=NS(can_pin_messages=self.members_may_pin))

    async def unpin_chat_message(self, *a, **kw):
        pass

    async def get_chat_member(self, chat_id, user_id):
        return NS(status="administrator" if user_id in self.admins else "member")


fake_bot = FakeBot()


def run(coro):
    return asyncio.run(coro)


def group_update(user_id, name, sender_chat=None, text=None, reply_to=None):
    replies = []

    async def reply_text(text, **kw):
        replies.append(text)

    message = NS(
        sender_chat=sender_chat,
        from_user=NS(id=user_id, full_name=name, is_bot=False),
        reply_text=reply_text,
        text=text,
        caption=None,
        reply_to_message=reply_to,
        message_id=900,
    )
    chat = NS(id=CHAT, type="supergroup")
    return NS(effective_message=message, effective_chat=chat, effective_user=message.from_user), replies


ctx = NS(bot=fake_bot, args=["Боулинг"])
u, _ = group_update(5, "Бота")
run(bot.meet_cmd(u, ctx))
new = conn.execute("SELECT max(id) FROM meets").fetchone()[0]
meet = bot.get_meet(conn, new)
assert (
    meet["title"] == "Боулинг" and meet["organizer_name"] == "Бота" and meet["message_id"] == 100 + len(fake_bot.sent)
)
assert bot.rsvps(conn, new)[bot.GO] == [(5, "Бота")]  # the organizer is counted in
assert "Идут (1): Бота" in fake_bot.sent[-1][1]

# an anonymous admin creates one: the group is the organizer and isn't counted as coming
u, _ = group_update(1087968824, "Group", sender_chat=NS(id=CHAT, title="Герои БК"))
run(bot.meet_cmd(u, NS(bot=fake_bot, args=[])))
anon = conn.execute("SELECT max(id) FROM meets").fetchone()[0]
assert bot.get_meet(conn, anon)["organizer_name"] == "Герои БК" and bot.rsvps(conn, anon)[bot.GO] == []
assert bot.get_meet(conn, anon)["title"] == "Встреча"

# rsvp buttons
answers = []


def tap(data, user_id, name, chat=None, message_id=1):
    """A button tapped in the user's private chat with the bot, unless a chat is given."""

    async def answer(text=None, **kw):
        answers.append(text)

    async def edit_message_text(text, **kw):
        answers.append(("edit", text))

    message = NS(chat=chat or NS(id=user_id, type="private"), message_id=message_id)
    query = NS(
        data=data,
        from_user=NS(id=user_id, full_name=name),
        message=message,
        answer=answer,
        edit_message_text=edit_message_text,
    )
    return NS(callback_query=query, effective_user=query.from_user)


GROUP = NS(id=CHAT, type="supergroup")


def card_tap(data, user_id, name, meet_id):
    """A button tapped under the meetup's card in the group."""
    return tap(data, user_id, name, GROUP, bot.get_meet(conn, meet_id)["message_id"])


run(bot.rsvp_button(card_tap(f"r:{new}:maybe", 6, "Диана", new), ctx))
assert answers[-1] == "Отметил: 🤔 Может" and "Может (1): Диана" in fake_bot.edits[-1][2]
run(bot.rsvp_button(card_tap(f"r:{new}:maybe", 6, "Диана", new), ctx))
assert answers[-1] == "Убрал отметку"
# forged callback data: an rsvp for this meetup tapped anywhere but under its card is refused
run(bot.rsvp_button(tap(f"r:{new}:go", 66, "Чужой"), ctx))  # from a private chat
run(bot.rsvp_button(tap(f"r:{new}:go", 66, "Чужой", NS(id=-100555, type="supergroup"), 1), ctx))  # another group
run(bot.rsvp_button(tap(f"r:{new}:go", 66, "Чужой", GROUP, 1), ctx))  # another message of this group
assert answers[-3:] == [bot.STALE] * 3 and all(u != 66 for u, _ in bot.rsvps(conn, new)[bot.GO])
# edit menus work only in private: a forged "back" on the group card neither shows nor edits anything
edits_before = len(answers)
run(bot.back_or_edit(card_tap(f"e:{new}:back", 5, "Бота", new), ctx))
run(bot.back_or_edit(card_tap(f"e:{new}:title", 5, "Бота", new), ctx))
assert answers[edits_before:] == [bot.PRIVATE_ONLY, bot.PRIVATE_ONLY]
run(bot.back_or_edit(tap(f"e:{new}:back", 66, "Чужой"), ctx))  # in private, but not the organizer or an admin
assert answers[-1] == bot.NOT_ALLOWED

# only the organizer or an admin can edit; anyone else is told why
run(bot.back_or_edit(tap(f"e:{new}:title", 6, "Диана"), ctx))
assert answers[-1].startswith("Менять встречу может")
run(bot.back_or_edit(tap(f"e:{new}:title", 5, "Бота"), ctx))
assert answers[-1][0] == "edit" and "Как назовём" in answers[-1][1]
assert conn.execute("SELECT meet_id, field FROM editing WHERE user_id = 5").fetchone() == (new, "title")
fake_bot.admins.add(6)
# an admin hands the anonymous meetup over: to someone who answered, or to themselves
bot.set_rsvp(conn, anon, 7, "Ами", bot.MAYBE)
run(bot.back_or_edit(tap(f"e:{anon}:org", 6, "Диана"), ctx))
assert "Кто организатор" in answers[-1][1]
text, markup = bot.organizer_menu(conn, bot.get_meet(conn, anon), 6)
assert [b.text for row in markup.inline_keyboard for b in row] == ["🤔 Ами", "🙋 Я", "↩️ Назад"]
assert "Выбрать пока не из кого" in bot.organizer_menu(conn, bot.get_meet(conn, new), 5)[0]
run(bot.organizer_button(tap(f"o:{anon}:7", 6, "Диана"), ctx))
assert (
    bot.get_meet(conn, anon)["organizer_name"] == "Ами"
    and answers[-1][0] == "edit"
    and "Организатор теперь Ами" in answers[-1][1]
)
assert "Организатор: Ами" in fake_bot.edits[-1][2]
run(bot.organizer_button(tap(f"o:{anon}:6", 6, "Диана"), ctx))
assert bot.get_meet(conn, anon)["organizer_name"] == "Диана"
run(bot.organizer_button(tap(f"o:{anon}:12345", 6, "Диана"), ctx))  # a stranger can't be picked
assert answers[-1] == "Этого человека нет среди отметившихся." and bot.get_meet(conn, anon)["organizer_name"] == "Диана"
run(bot.organizer_button(tap(f"o:{anon}:7", 8, "Кирилл"), ctx))  # not an admin, not the organizer
assert answers[-1].startswith("Менять встречу может") and bot.get_meet(conn, anon)["organizer_name"] == "Диана"

# booking: on, details asked; off again
run(bot.back_or_edit(tap(f"e:{new}:book", 5, "Бота"), ctx))
assert bot.get_meet(conn, new)["booked"] == 1 and conn.execute(
    "SELECT field FROM editing WHERE user_id = 5"
).fetchone() == ("booking",)
assert "Бронь: ✅ есть" in fake_bot.edits[-1][2]
run(bot.back_or_edit(tap(f"e:{new}:back", 5, "Бота"), ctx))
assert conn.execute("SELECT 1 FROM editing WHERE user_id = 5").fetchone() is None
run(bot.back_or_edit(tap(f"e:{new}:book", 5, "Бота"), ctx))
assert bot.get_meet(conn, new)["booked"] == 0

# cancel asks first, then closes the card
run(bot.back_or_edit(tap(f"e:{new}:cancel?", 5, "Бота"), ctx))
assert bot.get_meet(conn, new)["status"] == "active" and "Отменить встречу" in answers[-1][1]
run(bot.back_or_edit(tap(f"e:{new}:cancel", 5, "Бота"), ctx))
assert bot.get_meet(conn, new)["status"] == "cancelled"
assert fake_bot.edits[-1][2].startswith("🚫 Отменена: ") and fake_bot.edits[-1][3] is None
run(bot.rsvp_button(card_tap(f"r:{new}:go", 7, "Ами", new), ctx))
assert answers[-1] == "Эта встреча уже закрыта."

# --- "@bot" in a reply to a message about a get-together
newest = lambda: bot.get_meet(conn, conn.execute("SELECT max(id) FROM meets").fetchone()[0])  # noqa: E731
idea = NS(
    text="Го на шашлыки в субботу в 18:00?",
    caption=None,
    message_id=777,
    sender_chat=None,
    from_user=NS(id=2, full_name="Дима", is_bot=False),
)
u, replies = group_update(5, "Бота", text="@Hokage_Meet_Bot", reply_to=idea)
run(bot.on_mention(u, ctx))
meet = newest()
assert meet["title"] == "Го на шашлыки в субботу в 18:00" and meet["date"].weekday() == 5  # handlers use the real today
assert meet["time"] == T(18, 0) and fake_bot.replied_to[-1] == 777
# the one who suggested it organizes and is counted in; the one who tagged the bot isn't signed up for them
assert (
    meet["organizer_name"] == "Дима"
    and meet["organizer_id"] == 2
    and bot.rsvps(conn, meet["id"])[bot.GO] == [(2, "Дима")]
)
# no reply: the text after the mention is the meetup
u, replies = group_update(5, "Бота", text="@hokage_meet_bot Боулинг завтра в 20:00")
run(bot.on_mention(u, ctx))
meet = newest()
assert meet["title"] == "Боулинг завтра в 20:00" and meet["time"] == T(20, 0) and fake_bot.replied_to[-1] == 900
# just a mention, nothing to go on: a hint, no meetup
before = newest()["id"]
u, replies = group_update(5, "Бота", text="@hokage_meet_bot")
run(bot.on_mention(u, ctx))
assert newest()["id"] == before and "ответьте на сообщение" in replies[0]
# someone else's mention is ignored
u, replies = group_update(5, "Бота", text="@diana_k63 ты идёшь?")
run(bot.on_mention(u, ctx))
assert newest()["id"] == before and replies == []
# /meet as a reply works the same way
u, _ = group_update(
    5,
    "Бота",
    text="/meet",
    reply_to=NS(
        text="кино в пятницу?",
        caption=None,
        message_id=555,
        sender_chat=None,
        from_user=NS(id=3, full_name="Ами", is_bot=False),
    ),
)
run(bot.meet_cmd(u, NS(bot=fake_bot, args=[])))
assert newest()["title"] == "Кино в пятницу" and newest()["date"].weekday() == 4
assert fake_bot.replied_to[-1] == 555 and newest()["organizer_name"] == "Ами"
# a reply to a bot's message: the one who asked organizes
u, _ = group_update(
    5,
    "Бота",
    text="@hokage_meet_bot",
    reply_to=NS(
        text="Напоминание: кино",
        caption=None,
        message_id=556,
        sender_chat=None,
        from_user=NS(id=99, full_name="SomeBot", is_bot=True),
    ),
)
run(bot.on_mention(u, ctx))
assert newest()["organizer_name"] == "Бота"
# an anonymous admin's suggestion: the group organizes, nobody is signed up
u, _ = group_update(
    5,
    "Бота",
    text="@hokage_meet_bot",
    reply_to=NS(
        text="Каток в вс",
        caption=None,
        message_id=557,
        sender_chat=NS(id=CHAT, title="Герои БК"),
        from_user=NS(id=1087968824, full_name="Group", is_bot=True),
    ),
)
run(bot.on_mention(u, ctx))
assert newest()["organizer_name"] == "Герои БК" and bot.rsvps(conn, newest()["id"])[bot.GO] == []

# --- replies to a card
poker = bot.create_meet(conn, CHAT, "Покер", 5, "Бота")
conn.execute("UPDATE meets SET message_id = 321 WHERE id = ?", (poker,))
card = NS(message_id=321, from_user=NS(id=4242, is_bot=True), text="📅 Покер", caption=None, sender_chat=None)
u, replies = group_update(2, "Олег", text="Среда", reply_to=card)
run(bot.on_card_reply(u, ctx))
assert "💡 Олег предлагает: Ср" in replies[0] and bot.get_meet(conn, poker)["date"] is None  # a suggestion only
u, replies = group_update(2, "Олег", text="ахаха", reply_to=card)
run(bot.on_card_reply(u, ctx))
assert replies == []  # chat talk: nothing
u, replies = group_update(5, "Бота", text="давай в среду в 20:00", reply_to=card)
run(bot.on_card_reply(u, ctx))  # the organizer sets it straight away
meet = bot.get_meet(conn, poker)
assert meet["date"].weekday() == 2 and meet["time"] == T(20, 0) and replies[0].startswith("🕖 Записал: Ср")
u, replies = group_update(1087968824, "Group", sender_chat=NS(id=CHAT, title="Герои БК"), text="19:30", reply_to=card)
run(bot.on_card_reply(u, ctx))  # an anonymous admin counts as the organizer
assert bot.get_meet(conn, poker)["time"] == T(19, 30)
# accepting a suggestion: only the organizer or an admin, only under the suggestion in the group
soon = dt.datetime.now(TZ).date() + dt.timedelta(days=9)  # handlers use the real today
accept = f"w:{poker}:{soon:%Y%m%d}:-"
run(bot.accept_when(tap(accept, 7, "Ами", GROUP, 322), ctx))
assert answers[-1].startswith("Принять может") and bot.get_meet(conn, poker)["date"] != soon
run(bot.accept_when(tap(accept, 5, "Бота"), ctx))  # tapped outside the meetup's group
assert answers[-1] == bot.STALE and bot.get_meet(conn, poker)["date"] != soon
run(bot.accept_when(tap(f"w:{poker}:20261399:-", 5, "Бота", GROUP, 322), ctx))  # forged, not a date
assert answers[-1] == bot.STALE
past = dt.datetime.now(TZ).date() - dt.timedelta(days=1)
run(bot.accept_when(tap(f"w:{poker}:{past:%Y%m%d}:-", 5, "Бота", GROUP, 322), ctx))
assert answers[-1] == "Этот день уже прошёл." and bot.get_meet(conn, poker)["date"] != past
run(bot.accept_when(tap(accept, 5, "Бота", GROUP, 322), ctx))
meet = bot.get_meet(conn, poker)
assert (
    meet["date"] == soon
    and meet["time"] == T(19, 30)
    and answers[-1][1] == f"✅ Принято: {bot.human_date(soon)}, 19:30"
)
assert bot.when_code(D(2026, 12, 18), None) == ("20261218", "-")
# a reply to someone else's message is not about a card; a mention in reply to a card makes no new meetup
u, replies = group_update(5, "Бота", text="среда", reply_to=NS(message_id=1, from_user=NS(id=2, is_bot=False)))
run(bot.on_card_reply(u, ctx))
assert replies == []
count = conn.execute("SELECT COUNT(*) FROM meets").fetchone()[0]
u, replies = group_update(5, "Бота", text="@hokage_meet_bot среда", reply_to=card)
run(bot.on_mention(u, ctx))
assert conn.execute("SELECT COUNT(*) FROM meets").fetchone()[0] == count

# --- places: from a reply to a card, or from a mention
PCHAT = -100424242
PGROUP = NS(id=PCHAT, type="supergroup")


def place_update(user_id, name, text=None, reply_to=None, sender_chat=None, **extra):
    u, replies = group_update(user_id, name, sender_chat=sender_chat, text=text, reply_to=reply_to)
    u.effective_chat.id = PCHAT
    for k, v in extra.items():
        setattr(u.effective_message, k, v)
    return u, replies


def place_card(meet_id, message_id):
    conn.execute("UPDATE meets SET message_id = ? WHERE id = ?", (message_id, meet_id))
    return NS(message_id=message_id, from_user=NS(id=4242, is_bot=True), text="📅", caption=None, sender_chat=None)


def place_of(meet_id):
    return bot.get_meet(conn, meet_id)["place"]


def count_meets():
    return conn.execute("SELECT COUNT(*) FROM meets").fetchone()[0]


bot.fetch_2gis_title = lambda url: None  # no network in tests: the name is looked up in its own section below

# what counts as a place
M = lambda **kw: NS(text=kw.pop("text", None), caption=None, **kw)  # noqa: E731
assert bot.place_of(M(text="https://go.2gis.com/AbC12")) == "https://go.2gis.com/AbC12"
assert bot.place_of(M(text="смотрите https://yandex.kz/maps/-/CCU")) == "смотрите https://yandex.kz/maps/-/CCU"
assert bot.place_of(M(text="https://maps.app.goo.gl/xyz")) and bot.place_of(
    M(text="https://www.google.com/maps/place/x")
)
assert bot.place_of(M(text="ул. Абая 150, 2 этаж")) == "ул. Абая 150, 2 этаж"
assert bot.place_of(M(text="Место: Del Papa")) == "Del Papa" and bot.place_of(M(text="📍 Del Papa")) == "Del Papa"
assert bot.place_of(M(text="место https://example.com/x")) == "https://example.com/x"
for chat_talk in [
    "ахаха",
    "https://youtube.com/watch?v=1",
    "https://www.google.com/search?q=x",
    "Место",
    "Местность 5",
    "ул",
]:
    assert bot.place_of(M(text=chat_talk)) is None, chat_talk
assert (
    bot.place_of(M(text="@hokage_meet_bot Место https://go.2gis.com/Q"), "hokage_meet_bot") == "https://go.2gis.com/Q"
)
assert bot.place_of(M(location=NS(longitude=76.9, latitude=43.2))) == "Точка на карте https://2gis.kz/geo/76.9,43.2"
venue = M(
    venue=NS(title="Del Papa", address="Абая 1", location=NS(longitude=76.9, latitude=43.2)),
    location=NS(longitude=76.9, latitude=43.2),
)
assert bot.place_of(venue) == "Del Papa, Абая 1 https://2gis.kz/geo/76.9,43.2"
assert len(bot.place_of(M(text="📍 " + "я" * 1000))) == bot.MAX_PLACE

# a reply to a card with a link: the organizer's sets it, an admin's and the anonymous group's too, others only suggest
p1 = bot.create_meet(conn, PCHAT, "Каток", 5, "Бота")
pcard = place_card(p1, 5001)
link = "https://go.2gis.com/AbC12"
u, replies = place_update(2, "Олег", text=link, reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert place_of(p1) is None and "💡 Олег предлагает место:" in replies[0]  # a suggestion only
offer = conn.execute("SELECT id, meet_id, place FROM place_offers ORDER BY id DESC").fetchone()
assert offer[1:] == (p1, link)
run(bot.accept_place(tap(f"p:{offer[0]}", 7, "Ами", PGROUP, 5002), ctx))  # not an editor
assert answers[-1].startswith("Принять может") and place_of(p1) is None
run(bot.accept_place(tap(f"p:{offer[0]}", 5, "Бота"), ctx))  # tapped outside the group
assert answers[-1] == bot.STALE and place_of(p1) is None
run(bot.accept_place(tap("p:99999", 5, "Бота", PGROUP, 5002), ctx))  # forged id
assert answers[-1] == bot.STALE
other_chat = tap(f"p:{offer[0]}", 5, "Бота", NS(id=-100999, type="supergroup"), 5002)
run(bot.accept_place(other_chat, ctx))  # another group's message
assert answers[-1] == bot.STALE and place_of(p1) is None
run(bot.accept_place(tap(f"p:{offer[0]}", 5, "Бота", PGROUP, 5002), ctx))
assert place_of(p1) == link and answers[-1][0] == "edit" and "Принято место" in answers[-1][1]
assert f'href="{link}"' in fake_bot.edits[-1][2] and fake_bot.edits[-1][1] == 5001  # the card was refreshed
assert conn.execute("SELECT COUNT(*) FROM place_offers WHERE id = ?", (offer[0],)).fetchone()[0] == 0
run(bot.accept_place(tap(f"p:{offer[0]}", 5, "Бота", PGROUP, 5002), ctx))  # taken once
assert answers[-1] == bot.STALE
# the organizer sets it straight away, with the existing card refresh
u, replies = place_update(5, "Бота", text="ул. Абая 150", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == "ул. Абая 150" and replies[0].startswith("📍 Записал место: ул. Абая 150")
assert "Где: ул. Абая 150" in fake_bot.edits[-1][2]
# an admin
fake_bot.admins.add(8)
u, replies = place_update(8, "Админ", text="Место Del Papa", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == "Del Papa"
# the anonymous admin: the group itself (sender_chat.id == chat id) edits the card
u, replies = place_update(1087968824, "Group", text=link, reply_to=pcard, sender_chat=NS(id=PCHAT, title="Герои БК"))
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == link and replies[0].startswith("📍 Записал место")
# another channel posting as itself is not the group
u, replies = place_update(1, "Канал", text="ул. Достык 5", reply_to=pcard, sender_chat=NS(id=-100111, title="Канал"))
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == link and "предлагает место" in replies[0]
# a shared location and a venue
u, replies = place_update(5, "Бота", reply_to=pcard, location=NS(longitude=76.9, latitude=43.2))
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == "Точка на карте https://2gis.kz/geo/76.9,43.2"
u, replies = place_update(2, "Олег", reply_to=pcard, venue=venue.venue, location=venue.location)
run(bot.on_card_reply(u, ctx))
assert (
    place_of(p1).startswith("Точка")
    and "Del Papa" in conn.execute("SELECT place FROM place_offers ORDER BY id DESC").fetchone()[0]
)
# day and place together: both set, or both suggested
u, replies = place_update(5, "Бота", text="в субботу в 18:00 https://go.2gis.com/Z", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
meet = bot.get_meet(conn, p1)
assert meet["time"] == T(18, 0) and meet["place"] == "в субботу в 18:00 https://go.2gis.com/Z"
assert "🕖 Записал" in replies[0] and "📍 Записал место" in replies[0]
u, replies = place_update(2, "Олег", text="в воскресенье 19:00 https://go.2gis.com/Y", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert bot.get_meet(conn, p1)["time"] == T(18, 0) and len(replies) == 2
assert "предлагает: Вс" in replies[0] and "предлагает место" in replies[1]
# a long place is cut and still escaped
u, replies = place_update(5, "Бота", text="📍 <b>" + "я" * 1000, reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert len(place_of(p1)) == bot.MAX_PLACE and "&lt;b&gt;" in fake_bot.edits[-1][2]
# plain chat talk and links that are not maps change nothing
before = place_of(p1)
for talk in ["ахаха", "https://youtube.com/watch?v=1"]:
    u, replies = place_update(5, "Бота", text=talk, reply_to=pcard)
    run(bot.on_card_reply(u, ctx))
    assert replies == [] and place_of(p1) == before
# suggestions are throttled per person, and the stored ones are capped
bot._started.clear()
bot.CREATE_LIMIT = 5  # the file raises it; the real limit is tested here
n_offers = conn.execute("SELECT COUNT(*) FROM place_offers").fetchone()[0]
for i in range(bot.CREATE_LIMIT + 3):
    u, replies = place_update(30, "Спамер", text=f"ул. Абая {i + 1}", reply_to=pcard)
    run(bot.on_card_reply(u, ctx))
assert conn.execute("SELECT COUNT(*) FROM place_offers").fetchone()[0] == n_offers + bot.CREATE_LIMIT
bot.CREATE_LIMIT = 1000
bot._started.clear()
with bot.db() as c2:
    for _i in range(bot.MAX_OFFERS + 10):
        bot.add_offer(c2, PCHAT, p1, (1, "x"), "p")
assert conn.execute("SELECT COUNT(*) FROM place_offers WHERE chat_id = ?", (PCHAT,)).fetchone()[0] == bot.MAX_OFFERS
# a closed card takes nothing
conn.execute("UPDATE meets SET status = 'cancelled' WHERE id = ?", (p1,))
u, replies = place_update(5, "Бота", text=link, reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert replies == [] and place_of(p1) != link
conn.execute("UPDATE meets SET status = 'active' WHERE id = ?", (p1,))

# "@bot Место ...": one active meetup gets the place, no new meetup is made
count = count_meets()
u, replies = place_update(5, "Бота", text=f"@hokage_meet_bot Место {link}")
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == f"{link}" and replies[0].startswith("📍 Записал место")
u, replies = place_update(2, "Олег", text="@hokage_meet_bot место ул. Абая 150")
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == link and "предлагает место: ул. Абая 150" in replies[0]
u, replies = place_update(5, "Бота", text="@hokage_meet_bot 📍 Del Papa")
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == "Del Papa"
# the anonymous admin (the group itself) from prod: a link after "Место"
u, replies = place_update(
    1087968824, "Group", text=f"@hokage_meet_bot Место {link}", sender_chat=NS(id=PCHAT, title="Герои БК")
)
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == link and replies[0].startswith("📍 Записал место")
# "Место" alone: a hint, nothing created, nothing changed
u, replies = place_update(5, "Бота", text="@hokage_meet_bot Место")
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == link and "Место" in replies[0]
# a reply to a message with a link and "Место" in the mention
u, replies = place_update(
    5,
    "Бота",
    text="@hokage_meet_bot место",
    reply_to=M(text="вот https://go.2gis.com/R", message_id=1, from_user=NS(id=3, is_bot=False)),
)
run(bot.on_mention(u, ctx))
assert count_meets() == count and place_of(p1) == "вот https://go.2gis.com/R"
# a mention that is a reply to a card goes through the card path, once
u, replies = place_update(5, "Бота", text=f"@hokage_meet_bot Место {link}", reply_to=pcard)
run(bot.on_mention(u, ctx))
assert count_meets() == count and replies == []
run(bot.on_card_reply(u, ctx))
assert count_meets() == count and place_of(p1) == link

# no active meetup: no meetup titled "Место ..." either
conn.execute("UPDATE meets SET status = 'cancelled' WHERE id = ?", (p1,))
u, replies = place_update(5, "Бота", text=f"@hokage_meet_bot Место {link}")
run(bot.on_mention(u, ctx))
assert count_meets() == count and "Сначала нужна встреча" in replies[0]
conn.execute("UPDATE meets SET status = 'active' WHERE id = ?", (p1,))

# several active meetups: ask which one with buttons
p2 = bot.create_meet(conn, PCHAT, "Кино", 6, "Диана")
pcard2 = place_card(p2, 5003)
u, replies = place_update(2, "Олег", text=f"@hokage_meet_bot Место {link}")
sent = []


async def keep_reply(text, **kw):
    sent.append((text, kw))


u.effective_message.reply_text = keep_reply
run(bot.on_mention(u, ctx))
assert count_meets() == count + 1 and place_of(p2) is None and place_of(p1) == link
text, kw = sent[-1]
buttons = [b for row in kw["reply_markup"].inline_keyboard for b in row]
assert [b.text for b in buttons] == ["Кино", "Каток"] and "Для какой встречи" in text
pick = next(b.callback_data for b in buttons if b.text == "Кино")
offer_id = int(pick.split(":")[1])
assert pick == f"q:{offer_id}:{p2}"
# only the author or an admin picks; under another group's message or with a forged meetup nothing happens
run(bot.choose_meet_for_place(tap(pick, 9, "Чужой", PGROUP, 5004), ctx))
assert answers[-1].startswith("Выбрать может") and place_of(p2) is None
run(bot.choose_meet_for_place(tap(pick, 2, "Олег"), ctx))
assert answers[-1] == bot.STALE
run(bot.choose_meet_for_place(tap(f"q:{offer_id}:{new}", 2, "Олег", PGROUP, 5004), ctx))  # a meetup of another chat
assert answers[-1] == bot.STALE and place_of(p2) is None
# the author is not an editor: the pick turns into a suggestion to accept
run(bot.choose_meet_for_place(tap(pick, 2, "Олег", PGROUP, 5004), ctx))
assert place_of(p2) is None and answers[-1][0] == "edit" and "Олег предлагает место" in answers[-1][1]
run(bot.choose_meet_for_place(tap(pick, 2, "Олег", PGROUP, 5004), ctx))  # the buttons are used up
assert answers[-1] == bot.STALE
accept_id = conn.execute("SELECT id FROM place_offers WHERE meet_id = ?", (p2,)).fetchone()[0]
run(bot.accept_place(tap(f"p:{accept_id}", 6, "Диана", PGROUP, 5004), ctx))
assert place_of(p2) == link
# an editor (the anonymous group) picks: set at once
u, replies = place_update(
    1087968824, "Group", text="@hokage_meet_bot Место Del Papa", sender_chat=NS(id=PCHAT, title="Герои БК")
)
u.effective_message.reply_text = keep_reply
run(bot.on_mention(u, ctx))
buttons = [b for row in sent[-1][1]["reply_markup"].inline_keyboard for b in row]
pick = next(b.callback_data for b in buttons if b.text == "Каток")
run(bot.choose_meet_for_place(tap(pick, 8, "Админ", PGROUP, 5004), ctx))  # a real admin taps for the group
assert place_of(p1) == "Del Papa" and answers[-1][0] == "edit" and "Записал место" in answers[-1][1]
# a bare 2GIS link gets the venue's name once, when it is saved; anything else is stored as typed
asked = []


def fake_title(url):
    asked.append(url)
    return "Пинта" if "pinta" in url else None


bot.fetch_2gis_title = fake_title
assert run(bot.named_place("https://go.2gis.com/pinta")) == "Пинта https://go.2gis.com/pinta"
assert run(bot.named_place("  https://2gis.kz/almaty/pinta ")) == "Пинта https://2gis.kz/almaty/pinta"
assert run(bot.named_place("https://go.2gis.com/unknown")) == "https://go.2gis.com/unknown"  # no name: the link
asked.clear()
for untouched in [
    "Del Papa https://go.2gis.com/pinta",
    "https://yandex.kz/maps/pinta",
    "ул. Абая 1",
    "https://evil.example/pinta",
]:
    assert run(bot.named_place(untouched)) == untouched
assert asked == []  # nothing but a lone 2GIS link is looked up
bot.fetch_2gis_title = lambda url: 1 / 0  # a broken lookup falls back silently
assert run(bot.named_place("https://go.2gis.com/pinta")) == "https://go.2gis.com/pinta"
import time as _time  # noqa: E402

bot.TITLE_TIMEOUT = 0.05  # a hanging lookup is cut off
bot.fetch_2gis_title = lambda url: _time.sleep(1) or "Поздно"
assert run(bot.named_place("https://go.2gis.com/pinta")) == "https://go.2gis.com/pinta"
bot.TITLE_TIMEOUT = 3
bot.fetch_2gis_title = fake_title
# the card shows "Пинта (2GIS)" for a link set from a reply, from a mention, and from an accepted suggestion
u, replies = place_update(5, "Бота", text="https://go.2gis.com/pinta", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert place_of(p1) == "Пинта https://go.2gis.com/pinta" and "Пинта</a> (2GIS)" in fake_bot.edits[-1][2]
assert "Пинта</a> (2GIS)" in replies[0]
u, replies = place_update(5, "Бота", text="@hokage_meet_bot Место https://go.2gis.com/pinta2")
u.effective_message.reply_text = keep_reply
bot.fetch_2gis_title = lambda url: "Другое"
conn.execute("UPDATE meets SET status = 'cancelled' WHERE id != ?", (p1,))
conn.execute("UPDATE meets SET status = 'active' WHERE id = ?", (p1,))
run(bot.on_mention(u, ctx))
assert place_of(p1) == "Другое https://go.2gis.com/pinta2"
u, replies = place_update(2, "Олег", text="https://go.2gis.com/pinta3", reply_to=pcard)
run(bot.on_card_reply(u, ctx))
assert "Другое" not in replies[0] and "open" not in replies[0]  # a suggestion shows the link as sent
offer_id = conn.execute("SELECT id FROM place_offers WHERE meet_id = ? ORDER BY id DESC", (p1,)).fetchone()[0]
bot.fetch_2gis_title = lambda url: "Пинта"
run(bot.accept_place(tap(f"p:{offer_id}", 5, "Бота", PGROUP, 5002), ctx))
assert place_of(p1) == "Пинта https://go.2gis.com/pinta3" and "Пинта</a> (2GIS)" in answers[-1][1]
bot.fetch_2gis_title = lambda url: None
conn.execute("UPDATE meets SET status = 'active' WHERE chat_id = ?", (PCHAT,))

# many meetups: only MAX_CHOICES buttons
for i in range(bot.MAX_CHOICES + 2):
    bot.create_meet(conn, PCHAT, f"Встреча {i}", 6, "Диана")
bot._started.clear()
u, replies = place_update(2, "Олег", text=f"@hokage_meet_bot Место {link}")
u.effective_message.reply_text = keep_reply
run(bot.on_mention(u, ctx))
assert len([b for row in sent[-1][1]["reply_markup"].inline_keyboard for b in row]) == bot.MAX_CHOICES

# --- a reply to a non-card message of the bot (the intro, /help) is a meetup request
import logging  # noqa: E402


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


capture = Capture()
bot.log.addHandler(capture)
bot.log.setLevel(logging.INFO)  # pytest may leave the root logger at WARNING
intro = NS(
    message_id=4200, from_user=NS(id=4242, is_bot=True), text="📅 Я помогаю собраться.", caption=None, sender_chat=None
)
intro.reply_to_message = None
before = newest()["id"]
u, replies = group_update(5, "Бота", text="Калик пятница 18 декабря", reply_to=intro)
run(bot.on_card_reply(u, ctx))
meet = newest()
assert meet["id"] == before + 1 and meet["title"] == "Калик пятница 18 декабря"
assert meet["date"] == D(2026, 12, 18) and meet["organizer_name"] == "Бота" and fake_bot.replied_to[-1] == 900
assert any(line.startswith("meet created: ") and "via=reply" in line for line in capture.lines)
# with a mention inside, the mention is dropped from the title
u, replies = group_update(5, "Бота", text="@hokage_meet_bot Шашлыки в субботу", reply_to=intro)
run(bot.on_card_reply(u, ctx))
assert newest()["title"] == "Шашлыки в субботу" and newest()["date"].weekday() == 5
# nothing to make a title of: a hint, no meetup
before = newest()["id"]
u, replies = group_update(5, "Бота", text="@hokage_meet_bot", reply_to=intro)
run(bot.on_card_reply(u, ctx))
assert newest()["id"] == before and len(replies) == 1 and "/meet@hokage_meet_bot" in replies[0]
assert any("hint sent" in line for line in capture.lines)
# a reply from another bot is nobody's request
u, replies = group_update(5, "Бота", text="Шашлыки", reply_to=intro)
u.effective_message.from_user = NS(id=99, full_name="Other", is_bot=True)
run(bot.on_card_reply(u, ctx))
assert newest()["id"] == before and replies == []
# a reminder under a card is not the intro: replying "ок" to it makes no meetup
reminder = NS(
    message_id=43,
    from_user=NS(id=4242, is_bot=True),
    text="Завтра в 19:00",
    caption=None,
    sender_chat=None,
    reply_to_message=card,
)
u, replies = group_update(2, "Олег", text="Ок, буду", reply_to=reminder)
run(bot.on_card_reply(u, ctx))
assert newest()["id"] == before and replies == []
# ignored updates leave a trace
capture.lines.clear()
u, replies = group_update(5, "Бота", text="среда", reply_to=NS(message_id=1, from_user=NS(id=2, is_bot=False)))
run(bot.on_card_reply(u, ctx))
assert capture.lines == ["ignored: chat=%s message=900 reason=reply to someone else's message" % CHAT]
u, replies = group_update(5, "Бота", text="@diana_k63 ты идёшь?")
run(bot.on_mention(u, ctx))
assert capture.lines[-1].endswith("reason=mention of someone else")
u, _ = group_update(5, "Бота", text="/meet")
run(bot.meet_cmd(u, NS(bot=fake_bot, args=["Кино"])))
assert capture.lines[-1].startswith("meet created: ") and "via=command" in capture.lines[-1]
bot.log.removeHandler(capture)

# the intro names the bot in commands and explains the admin right
text = bot.GROUP_HELP.format(bot="hokage_meet_bot")
assert "/meet@hokage_meet_bot Шашлыки в субботу" in text and "@hokage_meet_bot Шашлыки в сб" in text
assert "«Закреплять сообщения»" in text and "ответом на это сообщение" in text

# --- the remaining handlers: help, list, editing in private, polls, membership, migration, tick
ORG = 7
hid = bot.create_meet(conn, CHAT, "Квиз", ORG, "Орг")
conn.execute("UPDATE meets SET message_id = 500 WHERE id = ?", (hid,))
private_ctx = NS(bot=fake_bot, args=[])


def private_update(user_id, text=None, location=None):
    replies = []

    async def reply_text(text, **kw):
        replies.append(text)

    message = NS(text=text, location=location, reply_text=reply_text, message_id=1)
    user = NS(id=user_id, full_name="Орг", is_bot=False)
    return NS(effective_message=message, effective_chat=NS(id=user_id, type="private"), effective_user=user), replies


# /start and /help: group hint, private welcome, deep link to the editor
u, replies = group_update(ORG, "Орг")
run(bot.help_cmd(u, private_ctx))
assert len(replies) == 1 and "hokage_meet_bot" in replies[0]
u, replies = private_update(ORG)
run(bot.help_cmd(u, private_ctx))
assert replies == [bot.PRIVATE_HELP]
u, replies = private_update(ORG)
run(bot.help_cmd(u, NS(bot=fake_bot, args=[f"m{hid}"])))
assert "Квиз" in replies[0]
u, replies = private_update(99)  # not the organizer, not an admin
run(bot.help_cmd(u, NS(bot=fake_bot, args=[f"m{hid}"])))
assert replies == [bot.NOT_ALLOWED]
u, replies = private_update(ORG)
run(bot.help_cmd(u, NS(bot=fake_bot, args=["m999999"])))
assert replies == ["Эта встреча уже закрыта."]

# /meets lists active meetups in a group and falls back to the help in private
u, replies = group_update(ORG, "Орг")
run(bot.meets_cmd(u, private_ctx))
assert "Квиз" in replies[0]
u, replies = private_update(ORG)
run(bot.meets_cmd(u, private_ctx))
assert replies == [bot.PRIVATE_HELP]

# edit buttons: stranger refused, organizer starts editing the title
run(bot.edit_button(tap(f"e:{hid}:title", 99, "Чужой"), private_ctx))
assert answers[-1] == bot.NOT_ALLOWED
run(bot.edit_button(tap("e:999999:title", ORG, "Орг"), private_ctx))
assert answers[-1] == "Эта встреча уже закрыта."
run(bot.edit_button(tap(f"e:{hid}:title", ORG, "Орг"), private_ctx))
assert conn.execute("SELECT meet_id, field FROM editing WHERE user_id = ?", (ORG,)).fetchone() == (hid, "title")

# the next private message is the new title; without an edit in progress the bot explains how to start
u, replies = private_update(ORG, text="Квиз-вечер")
run(bot.private_text(u, private_ctx))
assert bot.get_meet(conn, hid)["title"] == "Квиз-вечер" and "Сохранил" in replies[0]
assert conn.execute("SELECT COUNT(*) FROM editing WHERE user_id = ?", (ORG,)).fetchone() == (0,)
u, replies = private_update(ORG, text="что-то")
run(bot.private_text(u, private_ctx))
assert "Изменить" in replies[0]
run(bot.edit_button(tap(f"e:{hid}:title", ORG, "Орг"), private_ctx))
u, replies = private_update(ORG, location=NS(longitude=76.9, latitude=43.2))
run(bot.private_text(u, private_ctx))
assert replies == ["Геолокация подходит только для места."]
run(bot.edit_button(tap(f"e:{hid}:place", ORG, "Орг"), private_ctx))
u, replies = private_update(ORG, location=NS(longitude=76.9, latitude=43.2))
run(bot.private_text(u, private_ctx))
assert "2gis.kz/geo/76.9,43.2" in bot.get_meet(conn, hid)["place"]

# poll answers are recorded only for known polls
conn.execute("UPDATE meets SET poll_id = 'poll-1' WHERE id = ?", (hid,))
voter = NS(id=11, full_name="Голосующий")
run(bot.poll_answer(NS(poll_answer=NS(poll_id="poll-1", user=voter, voter_chat=None, option_ids=[0, 2])), private_ctx))
run(bot.poll_answer(NS(poll_answer=NS(poll_id="other", user=voter, voter_chat=None, option_ids=[1])), private_ctx))
run(bot.poll_answer(NS(poll_answer=NS(poll_id="poll-1", user=None, voter_chat=None, option_ids=[1])), private_ctx))
assert conn.execute("SELECT user_id, options FROM votes WHERE poll_id = 'poll-1'").fetchall() == [(11, "0,2")]
assert conn.execute("SELECT COUNT(*) FROM votes WHERE poll_id = 'other'").fetchone() == (0,)


# the bot is added to a group: it introduces itself once, and ignores leaving and private chats
def member_update(old, new, chat_type="supergroup"):
    return NS(
        my_chat_member=NS(
            chat=NS(id=CHAT, type=chat_type),
            old_chat_member=NS(status=old),
            new_chat_member=NS(status=new),
        )
    )


fake_bot.sent.clear()
run(bot.membership(member_update("left", "member"), private_ctx))
assert len(fake_bot.sent) == 1 and "hokage_meet_bot" in fake_bot.sent[0][1]
fake_bot.sent.clear()
run(bot.membership(member_update("member", "left"), private_ctx))
run(bot.membership(member_update("left", "member", "private"), private_ctx))
assert fake_bot.sent == []

# group upgraded to a supergroup: meetups follow it
OLD_CHAT, NEW_CHAT = -4242, -1004242
mig = bot.create_meet(conn, OLD_CHAT, "Переезд", ORG, "Орг")
run(
    bot.migrate_chat(
        NS(effective_message=NS(migrate_to_chat_id=NEW_CHAT, migrate_from_chat_id=None, chat_id=OLD_CHAT)), private_ctx
    )
)
assert bot.get_meet(conn, mig)["chat_id"] == NEW_CHAT
run(
    bot.migrate_chat(
        NS(effective_message=NS(migrate_to_chat_id=None, migrate_from_chat_id=NEW_CHAT, chat_id=OLD_CHAT)), private_ctx
    )
)
assert bot.get_meet(conn, mig)["chat_id"] == OLD_CHAT

# the minute tick: reminder the evening before (once), then the finished meetup is closed
tick_meet = bot.create_meet(conn, CHAT, "Тик", ORG, "Орг")
conn.execute("UPDATE meets SET message_id = 501, date = ?, time = '19:00' WHERE id = ?", ("2026-12-15", tick_meet))
evening = dt.datetime(2026, 12, 14, 20, 0, tzinfo=bot.TZ)
real_dt = bot.dt


class FrozenDatetime(real_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return frozen[0]


frozen = [evening]
bot.dt = NS(**{k: getattr(real_dt, k) for k in dir(real_dt) if not k.startswith("__")})
bot.dt.datetime = FrozenDatetime
try:
    fake_bot.sent.clear()
    run(bot.tick(private_ctx))
    run(bot.tick(private_ctx))
    assert len([m for m in fake_bot.sent if "Завтра «Тик»" in m[1]]) == 1, fake_bot.sent
    frozen[0] = dt.datetime(2026, 12, 20, 12, 0, tzinfo=bot.TZ)
    run(bot.tick(private_ctx))
    assert bot.get_meet(conn, tick_meet)["status"] == "done"
finally:
    bot.dt = real_dt

# --- pinning: only for those who could pin themselves -----------------------
PIN_CHAT = -100777
pin_ctx = NS(bot=fake_bot, args=["Пины"])


def pin_update(user_id, sender_chat=None):
    u, replies = group_update(user_id, "Пин", sender_chat=sender_chat)
    u.effective_chat = NS(id=PIN_CHAT, type="supergroup")
    return u


fake_bot.pins.clear()
run(bot.meet_cmd(pin_update(31), pin_ctx))  # a member, members may not pin: posted, not pinned
assert fake_bot.pins == [] and newest()["chat_id"] == PIN_CHAT
fake_bot.admins.add(32)
run(bot.meet_cmd(pin_update(32), pin_ctx))  # an admin: pinned
run(bot.meet_cmd(pin_update(1087968824, NS(id=PIN_CHAT, title="Пины")), pin_ctx))  # an anonymous admin: pinned
assert len(fake_bot.pins) == 2
fake_bot.members_may_pin = True
run(bot.meet_cmd(pin_update(31), pin_ctx))  # members may pin here: pinned
assert len(fake_bot.pins) == 3
fake_bot.members_may_pin = False

# --- limits: starting meetups too fast, too many active in a chat ------------
bot.CREATE_LIMIT = 5
assert [bot.start_attempts(1, 2, now=t) for t in range(8)] == [1, 2, 3, 4, 5, 6, 7, 7]  # a flood isn't stored
assert bot.start_attempts(1, 2, now=bot.CREATE_WINDOW + 10) == 1  # the window has passed
assert bot.start_attempts(1, 3, now=6) == 1  # per person
bot._started.clear()
FLOOD_CHAT = -100888
flood = []
for _ in range(7):
    u, replies = group_update(41, "Флуд")
    u.effective_chat = NS(id=FLOOD_CHAT, type="supergroup")
    run(bot.meet_cmd(u, NS(bot=fake_bot, args=["Флуд"])))
    flood.append(replies)
assert conn.execute("SELECT COUNT(*) FROM meets WHERE chat_id = ?", (FLOOD_CHAT,)).fetchone() == (5,)
assert flood[5] == [bot.TOO_FAST] and flood[6] == []  # told once, then dropped silently
bot.CREATE_LIMIT = 1000
for i in range(bot.MAX_ACTIVE - 5):
    bot.create_meet(conn, FLOOD_CHAT, f"Встреча {i}", 41, "Флуд")
u, replies = group_update(42, "Ещё")
u.effective_chat = NS(id=FLOOD_CHAT, type="supergroup")
run(bot.meet_cmd(u, NS(bot=fake_bot, args=["Лишняя"])))
assert replies == [bot.TOO_MANY.format(n=bot.MAX_ACTIVE)]
assert conn.execute("SELECT COUNT(*) FROM meets WHERE chat_id = ?", (FLOOD_CHAT,)).fetchone() == (bot.MAX_ACTIVE,)
# /meets lists at most MAX_ACTIVE, so the answer fits one message
for i in range(3):
    bot.create_meet(conn, FLOOD_CHAT, f"Старая {i}", 41, "Флуд")
listing = bot.upcoming_text(conn, FLOOD_CHAT)
assert listing.count("• ") == bot.MAX_ACTIVE and listing.endswith("…и ещё 3")

# --- forged ids and deep links don't crash handlers -------------------------
u, replies = private_update(ORG)
run(bot.help_cmd(u, NS(bot=fake_bot, args=["m²"])))  # not an ASCII number: the welcome
assert replies == [bot.PRIVATE_HELP]


# --- errors: logged without the update's text, a tapped button is answered ----
class Boom(Exception):
    pass


run(bot.on_error(NS(update_id=1, callback_query=tap("r:1:go", 5, "Бота").callback_query), NS(error=Boom("x"))))
assert answers[-1] == "Что-то пошло не так. Попробуйте ещё раз."
before = len(answers)
run(bot.on_error(None, NS(error=bot.NetworkError("timed out"))))  # transient: a warning, nothing to answer
assert len(answers) == before

# --- sentry: no bot token, request bodies or local variables leave -----------
TOKEN = "123456789:AAFakeTokenFakeTokenFakeTokenFake_-x"
crumb = {"type": "http", "data": {"url": f"https://api.telegram.org/bot{TOKEN}/sendMessage"}}
assert TOKEN not in str(bot.scrub(crumb)) and "bot[token]/sendMessage" in str(bot.scrub(crumb))
assert bot.scrub({"a": [f"x {TOKEN}", 1, None], "b": (TOKEN,)}) == {"a": ["x [token]", 1, None], "b": ["[token]"]}

# --- sentry is off unless SENTRY_DSN is set -----------------------------------
os.environ.pop("SENTRY_DSN", None)
assert bot.init_sentry() is False
os.environ["SENTRY_DSN"] = "https://key@o0.ingest.sentry.io/1"
assert bot.init_sentry() is True
os.environ.pop("SENTRY_DSN")
client = bot.sentry_sdk.get_client()
assert "httpx" not in client.integrations and "logging" in client.integrations
assert client.options["data_collection"]["stack_frame_variables"] is False
assert (
    client.options["data_collection"]["http_bodies"] == [] and client.options["data_collection"]["user_info"] is False
)

print("ok")


def test_all_checks_ran():
    # The checks above run at import time (a failed assert is a collection error); pytest needs one test to report.
    assert True
