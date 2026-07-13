"""Сбор и агрегация статистики по сообщениям Telegram-чата."""

from __future__ import annotations

import re
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from telethon.tl.types import (
    DocumentAttributeAnimated,
    DocumentAttributeAudio,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    InputStickerSetID,
    InputStickerSetShortName,
    Message,
    MessageActionChatAddUser,
    MessageActionChatDeletePhoto,
    MessageActionChatEditPhoto,
    MessageActionChatJoinedByLink,
    MessageActionPinMessage,
    MessageMediaContact,
    MessageMediaDocument,
    MessageMediaGeo,
    MessageMediaPhoto,
    MessageMediaPoll,
    MessageMediaWebPage,
    PeerUser,
    ReactionCustomEmoji,
    ReactionEmoji,
)

from .stopwords import DEFAULT_STOPWORDS

WORD_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9']+", re.UNICODE)
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
HASHTAG_RE = re.compile(r"#([a-zA-Zа-яА-ЯёЁ0-9_]+)", re.UNICODE)
MENTION_RE = re.compile(r"@([a-zA-Z0-9_]{3,})", re.UNICODE)
EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F"
    "\U0001F300-\U0001F5FF"
    "\U0001F680-\U0001F6FF"
    "\U0001F1E0-\U0001F1FF"
    "\U00002702-\U000027B0"
    "\U000024C2-\U0001F251"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "]+",
    flags=re.UNICODE,
)

SERVICE_ACTION_TYPES = frozenset(
    {
        MessageActionChatAddUser,
        MessageActionChatJoinedByLink,
        MessageActionChatEditPhoto,
        MessageActionChatDeletePhoto,
        MessageActionPinMessage,
    }
)

WEEKDAY_NAMES = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
)


@dataclass
class TopItem:
    label: str
    count: int
    extra: str = ""


@dataclass
class ChatStats:
    chat_title: str
    chat_id: int
    partner_name: str
    my_name: str
    analyzed_messages: int
    total_messages: int
    my_messages: int
    partner_messages: int
    service_messages: int
    empty_messages: int
    first_message_at: datetime | None
    last_message_at: datetime | None
    chat_duration_days: float
    my_share_percent: float
    partner_share_percent: float

    stickers_total: int
    my_stickers: int
    partner_stickers: int
    top_sticker: TopItem | None
    top_sticker_pack: TopItem | None
    top_stickers: list[TopItem]
    top_sticker_packs: list[TopItem]

    top_words_me: list[TopItem]
    top_words_partner: list[TopItem]
    top_words_all: list[TopItem]
    unique_words_me: int
    unique_words_partner: int

    top_emojis_me: list[TopItem]
    top_emojis_partner: list[TopItem]
    top_emojis_all: list[TopItem]

    media: dict[str, int]
    my_media: dict[str, int]
    partner_media: dict[str, int]

    replies_total: int
    my_replies: int
    partner_replies: int
    forwards_total: int
    edited_total: int
    my_edited: int
    partner_edited: int
    pinned_total: int

    links_total: int
    top_domains: list[TopItem]
    hashtags_total: int
    top_hashtags: list[TopItem]
    mentions_total: int
    top_mentions: list[TopItem]

    polls_total: int
    contacts_shared: int
    locations_shared: int
    voice_messages_total: int
    voice_duration_sec: float
    gifs_total: int
    photos_total: int
    videos_total: int
    documents_total: int

    reactions_total: int
    top_reactions: list[TopItem]

    avg_message_length_me: float
    avg_message_length_partner: float
    longest_message_me: str
    longest_message_partner: str
    total_chars_me: int
    total_chars_partner: int

    messages_by_hour: dict[int, int]
    messages_by_weekday: dict[str, int]
    messages_by_month: dict[str, int]
    top_active_days: list[TopItem]

    avg_response_time_me_sec: float | None
    avg_response_time_partner_sec: float | None
    median_response_time_me_sec: float | None
    median_response_time_partner_sec: float | None

    night_messages_percent: float
    weekend_messages_percent: float
    burst_days: list[TopItem]

    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        def serialize(obj: Any) -> Any:
            if isinstance(obj, datetime):
                return obj.isoformat()
            if isinstance(obj, TopItem):
                return {"label": obj.label, "count": obj.count, "extra": obj.extra}
            if isinstance(obj, list):
                return [serialize(x) for x in obj]
            if isinstance(obj, dict):
                return {k: serialize(v) for k, v in obj.items()}
            return obj

        return serialize(self.__dict__)


class ChatAnalyzer:
    """Потоковый анализатор: обрабатывает сообщения по одному без хранения всей истории."""

    __slots__ = ("my_id", "stopwords", "min_word_length", "top_n", "counters", "timeline")

    def __init__(
        self,
        my_id: int,
        stopwords: Iterable[str] | None = None,
        min_word_length: int = 3,
        top_n: int = 25,
    ) -> None:
        self.my_id = my_id
        self.stopwords = set(stopwords) if stopwords else set(DEFAULT_STOPWORDS)
        self.min_word_length = min_word_length
        self.top_n = top_n
        self.counters: dict[str, Any] = {}
        self.timeline: list[tuple[float, str]] = []
        self._reset()

    def _reset(self) -> None:
        self.counters = {
            "my": 0,
            "partner": 0,
            "service": 0,
            "empty": 0,
            "raw_total": 0,
            "stickers": Counter(),
            "sticker_packs": Counter(),
            "my_stickers": 0,
            "partner_stickers": 0,
            "words_me": Counter(),
            "words_partner": Counter(),
            "words_all": Counter(),
            "emojis_me": Counter(),
            "emojis_partner": Counter(),
            "emojis_all": Counter(),
            "media": Counter(),
            "my_media": Counter(),
            "partner_media": Counter(),
            "domains": Counter(),
            "hashtags": Counter(),
            "mentions": Counter(),
            "reactions": Counter(),
            "by_hour": Counter(),
            "by_weekday": Counter(),
            "by_month": Counter(),
            "by_day": Counter(),
            "chars_me": 0,
            "chars_partner": 0,
            "replies_my": 0,
            "replies_partner": 0,
            "edited_my": 0,
            "edited_partner": 0,
            "forwards": 0,
            "pinned": 0,
            "links": 0,
            "polls": 0,
            "contacts": 0,
            "locations": 0,
            "voice_count": 0,
            "voice_duration": 0.0,
            "gifs": 0,
            "photos": 0,
            "videos": 0,
            "documents": 0,
            "reactions_total": 0,
            "longest_me": ("", 0),
            "longest_partner": ("", 0),
            "response_times_me": [],
            "response_times_partner": [],
            "first_ts": None,
            "last_ts": None,
        }
        self.timeline = []

    def feed(self, msg: Message) -> None:
        self.counters["raw_total"] += 1

        if not isinstance(msg, Message):
            return

        if msg.action and type(msg.action) in SERVICE_ACTION_TYPES:
            self.counters["service"] += 1
            return

        sender = self._sender_key(msg)
        if sender is None:
            self.counters["service"] += 1
            return

        msg_dt = msg.date
        if msg_dt.tzinfo is None:
            msg_dt = msg_dt.replace(tzinfo=timezone.utc)

        ts = msg_dt.timestamp()
        if self.counters["first_ts"] is None or ts < self.counters["first_ts"]:
            self.counters["first_ts"] = ts
        if self.counters["last_ts"] is None or ts > self.counters["last_ts"]:
            self.counters["last_ts"] = ts

        self.timeline.append((ts, sender))
        self.counters[sender] += 1

        hour = msg_dt.hour
        weekday = WEEKDAY_NAMES[msg_dt.weekday()]
        month_key = f"{msg_dt.year:04d}-{msg_dt.month:02d}"
        day_key = f"{msg_dt.year:04d}-{msg_dt.month:02d}-{msg_dt.day:02d}"

        self.counters["by_hour"][hour] += 1
        self.counters["by_weekday"][weekday] += 1
        self.counters["by_month"][month_key] += 1
        self.counters["by_day"][day_key] += 1

        text = msg.message or ""
        if text:
            text = text.strip()

        if not text and not msg.media:
            self.counters["empty"] += 1

        if text:
            self._process_text(text, sender)
            length = len(text)
            if sender == "my":
                self.counters["chars_me"] += length
                if length > self.counters["longest_me"][1]:
                    self.counters["longest_me"] = (text[:500], length)
            else:
                self.counters["chars_partner"] += length
                if length > self.counters["longest_partner"][1]:
                    self.counters["longest_partner"] = (text[:500], length)

        if msg.reply_to:
            if sender == "my":
                self.counters["replies_my"] += 1
            else:
                self.counters["replies_partner"] += 1

        if msg.fwd_from:
            self.counters["forwards"] += 1

        if msg.edit_date:
            if sender == "my":
                self.counters["edited_my"] += 1
            else:
                self.counters["edited_partner"] += 1

        if msg.pinned:
            self.counters["pinned"] += 1

        self._process_media(msg, sender)

        reactions = msg.reactions
        if reactions and reactions.results:
            for reaction in reactions.results:
                self.counters["reactions_total"] += reaction.count
                label = self._reaction_label(reaction.reaction)
                self.counters["reactions"][label] += reaction.count

    def build_stats(
        self,
        chat_title: str,
        chat_id: int,
        partner_name: str,
        my_name: str,
    ) -> ChatStats:
        self._compute_response_times()

        c = self.counters
        total = c["my"] + c["partner"]
        first_dt = datetime.fromtimestamp(c["first_ts"], tz=timezone.utc) if c["first_ts"] else None
        last_dt = datetime.fromtimestamp(c["last_ts"], tz=timezone.utc) if c["last_ts"] else None
        duration_days = 0.0
        if c["first_ts"] and c["last_ts"]:
            duration_days = max((c["last_ts"] - c["first_ts"]) / 86400, 0.0)

        stickers_total = sum(c["stickers"].values())
        night_count = sum(c["by_hour"].get(h, 0) for h in (*range(0, 6), 23))
        weekend_count = c["by_weekday"].get("Суббота", 0) + c["by_weekday"].get("Воскресенье", 0)

        return ChatStats(
            chat_title=chat_title,
            chat_id=chat_id,
            partner_name=partner_name,
            my_name=my_name,
            analyzed_messages=total,
            total_messages=c["raw_total"],
            my_messages=c["my"],
            partner_messages=c["partner"],
            service_messages=c["service"],
            empty_messages=c["empty"],
            first_message_at=first_dt,
            last_message_at=last_dt,
            chat_duration_days=round(duration_days, 2),
            my_share_percent=round(c["my"] / total * 100, 2) if total else 0.0,
            partner_share_percent=round(c["partner"] / total * 100, 2) if total else 0.0,
            stickers_total=stickers_total,
            my_stickers=c["my_stickers"],
            partner_stickers=c["partner_stickers"],
            top_sticker=self._top_item(c["stickers"]),
            top_sticker_pack=self._top_item(c["sticker_packs"]),
            top_stickers=self._top_list(c["stickers"]),
            top_sticker_packs=self._top_list(c["sticker_packs"]),
            top_words_me=self._top_list(c["words_me"]),
            top_words_partner=self._top_list(c["words_partner"]),
            top_words_all=self._top_list(c["words_all"]),
            unique_words_me=len(c["words_me"]),
            unique_words_partner=len(c["words_partner"]),
            top_emojis_me=self._top_list(c["emojis_me"]),
            top_emojis_partner=self._top_list(c["emojis_partner"]),
            top_emojis_all=self._top_list(c["emojis_all"]),
            media=dict(c["media"]),
            my_media=dict(c["my_media"]),
            partner_media=dict(c["partner_media"]),
            replies_total=c["replies_my"] + c["replies_partner"],
            my_replies=c["replies_my"],
            partner_replies=c["replies_partner"],
            forwards_total=c["forwards"],
            edited_total=c["edited_my"] + c["edited_partner"],
            my_edited=c["edited_my"],
            partner_edited=c["edited_partner"],
            pinned_total=c["pinned"],
            links_total=c["links"],
            top_domains=self._top_list(c["domains"]),
            hashtags_total=sum(c["hashtags"].values()),
            top_hashtags=self._top_list(Counter({f"#{k}": v for k, v in c["hashtags"].items()})),
            mentions_total=sum(c["mentions"].values()),
            top_mentions=self._top_list(Counter({f"@{k}": v for k, v in c["mentions"].items()})),
            polls_total=c["polls"],
            contacts_shared=c["contacts"],
            locations_shared=c["locations"],
            voice_messages_total=c["voice_count"],
            voice_duration_sec=round(c["voice_duration"], 1),
            gifs_total=c["gifs"],
            photos_total=c["photos"],
            videos_total=c["videos"],
            documents_total=c["documents"],
            reactions_total=c["reactions_total"],
            top_reactions=self._top_list(c["reactions"]),
            avg_message_length_me=round(c["chars_me"] / c["my"], 1) if c["my"] else 0.0,
            avg_message_length_partner=round(c["chars_partner"] / c["partner"], 1) if c["partner"] else 0.0,
            longest_message_me=c["longest_me"][0],
            longest_message_partner=c["longest_partner"][0],
            total_chars_me=c["chars_me"],
            total_chars_partner=c["chars_partner"],
            messages_by_hour=dict(sorted(c["by_hour"].items())),
            messages_by_weekday={day: c["by_weekday"].get(day, 0) for day in WEEKDAY_NAMES},
            messages_by_month=dict(sorted(c["by_month"].items())),
            top_active_days=self._top_list(c["by_day"]),
            avg_response_time_me_sec=self._avg(c["response_times_me"]),
            avg_response_time_partner_sec=self._avg(c["response_times_partner"]),
            median_response_time_me_sec=self._median(c["response_times_me"]),
            median_response_time_partner_sec=self._median(c["response_times_partner"]),
            night_messages_percent=round(night_count / total * 100, 2) if total else 0.0,
            weekend_messages_percent=round(weekend_count / total * 100, 2) if total else 0.0,
            burst_days=self._top_list(c["by_day"]),
            extra={
                "messages_per_day": round(total / duration_days, 2) if duration_days else total,
                "stickers_per_100_messages": round(stickers_total / total * 100, 2) if total else 0.0,
            },
        )

    def analyze(
        self,
        messages: list[Message],
        chat_title: str,
        chat_id: int,
        partner_name: str,
        my_name: str,
        on_progress: Callable[[int, int, float], None] | None = None,
    ) -> ChatStats:
        """Совместимость: пакетный режим для тестов и старого API."""
        self._reset()
        total = len(messages)
        started = time.perf_counter()
        last_report = started

        for index, msg in enumerate(messages, start=1):
            if on_progress and (
                index == 1
                or index == total
                or index % 200 == 0
                or time.perf_counter() - last_report >= 0.5
            ):
                on_progress(index, total, time.perf_counter() - started)
                last_report = time.perf_counter()
            self.feed(msg)

        return self.build_stats(chat_title, chat_id, partner_name, my_name)

    def _sender_key(self, msg: Message) -> str | None:
        if msg.out:
            return "my"
        from_id = msg.from_id
        if from_id is None:
            return "partner"
        if isinstance(from_id, PeerUser):
            return "my" if from_id.user_id == self.my_id else "partner"
        return "partner"

    def _process_text(self, text: str, sender: str) -> None:
        c = self.counters
        is_me = sender == "my"
        words_me = c["words_me"]
        words_partner = c["words_partner"]
        words_all = c["words_all"]
        emojis_me = c["emojis_me"]
        emojis_partner = c["emojis_partner"]
        emojis_all = c["emojis_all"]

        text_lower = text.lower()
        for raw in WORD_RE.findall(text_lower):
            if len(raw) < self.min_word_length or raw.isdigit() or raw in self.stopwords:
                continue
            words_all[raw] += 1
            if is_me:
                words_me[raw] += 1
            else:
                words_partner[raw] += 1

        for emoji in EMOJI_RE.findall(text):
            emojis_all[emoji] += 1
            if is_me:
                emojis_me[emoji] += 1
            else:
                emojis_partner[emoji] += 1

        urls = URL_RE.findall(text)
        c["links"] += len(urls)
        domains = c["domains"]
        for url in urls:
            domain = urlparse(url).netloc.lower().removeprefix("www.")
            if domain:
                domains[domain] += 1

        hashtags = c["hashtags"]
        for tag in HASHTAG_RE.findall(text):
            hashtags[tag.lower()] += 1

        mentions = c["mentions"]
        for mention in MENTION_RE.findall(text):
            mentions[mention.lower()] += 1

    def _process_media(self, msg: Message, sender: str) -> None:
        media = msg.media
        if media is None:
            return

        c = self.counters
        is_me = sender == "my"
        media_type = "unknown"

        if isinstance(media, MessageMediaPhoto):
            media_type = "photo"
            c["photos"] += 1
        elif isinstance(media, MessageMediaPoll):
            media_type = "poll"
            c["polls"] += 1
        elif isinstance(media, MessageMediaContact):
            media_type = "contact"
            c["contacts"] += 1
        elif isinstance(media, MessageMediaGeo):
            media_type = "location"
            c["locations"] += 1
        elif isinstance(media, MessageMediaWebPage):
            media_type = "link_preview"
        elif isinstance(media, MessageMediaDocument) and media.document:
            attrs = media.document.attributes
            sticker_attr = None
            audio_attr = None
            has_animated = False
            has_video = False

            for attr in attrs:
                if isinstance(attr, DocumentAttributeSticker):
                    sticker_attr = attr
                elif isinstance(attr, DocumentAttributeAudio):
                    audio_attr = attr
                elif isinstance(attr, DocumentAttributeAnimated):
                    has_animated = True
                elif isinstance(attr, DocumentAttributeVideo):
                    has_video = True

            if sticker_attr:
                media_type = "sticker"
                alt = sticker_attr.alt or "sticker"
                pack = self._sticker_pack_name(sticker_attr)
                key = f"{alt} ({pack})"
                c["stickers"][key] += 1
                c["sticker_packs"][pack] += 1
                if is_me:
                    c["my_stickers"] += 1
                else:
                    c["partner_stickers"] += 1
            elif has_animated:
                media_type = "gif"
                c["gifs"] += 1
            elif audio_attr:
                if audio_attr.voice:
                    media_type = "voice"
                    c["voice_count"] += 1
                    c["voice_duration"] += float(audio_attr.duration or 0)
                else:
                    media_type = "audio"
            elif has_video:
                media_type = "video"
                c["videos"] += 1
            elif (media.document.mime_type or "").lower().startswith("image/"):
                media_type = "photo"
                c["photos"] += 1
            else:
                media_type = "document"
                c["documents"] += 1

        c["media"][media_type] += 1
        if is_me:
            c["my_media"][media_type] += 1
        else:
            c["partner_media"][media_type] += 1

    def _compute_response_times(self) -> None:
        if not self.timeline:
            return

        self.timeline.sort(key=lambda item: item[0])
        prev_sender: str | None = None
        prev_ts: float | None = None
        response_me = self.counters["response_times_me"]
        response_partner = self.counters["response_times_partner"]

        for ts, sender in self.timeline:
            if prev_sender and prev_sender != sender and prev_ts is not None:
                delta = ts - prev_ts
                if 0 < delta <= 86400:
                    if sender == "my":
                        response_me.append(delta)
                    else:
                        response_partner.append(delta)
            prev_sender = sender
            prev_ts = ts

        self.timeline.clear()

    @staticmethod
    def _sticker_pack_name(sticker_attr: DocumentAttributeSticker) -> str:
        stickerset = sticker_attr.stickerset
        if isinstance(stickerset, InputStickerSetShortName):
            return stickerset.short_name
        if isinstance(stickerset, InputStickerSetID):
            return f"pack_id:{stickerset.id}"
        return "unknown_pack"

    def _reaction_label(self, reaction: Any) -> str:
        if isinstance(reaction, ReactionEmoji):
            return reaction.emoticon
        if isinstance(reaction, ReactionCustomEmoji):
            return f"custom:{reaction.document_id}"
        return "unknown"

    def _top_item(self, counter: Counter) -> TopItem | None:
        if not counter:
            return None
        label, count = counter.most_common(1)[0]
        return TopItem(label=label, count=count)

    def _top_list(self, counter: Counter) -> list[TopItem]:
        return [
            TopItem(label=label, count=count)
            for label, count in counter.most_common(self.top_n)
        ]

    @staticmethod
    def _avg(values: list[float]) -> float | None:
        if not values:
            return None
        return round(sum(values) / len(values), 1)

    @staticmethod
    def _median(values: list[float]) -> float | None:
        if not values:
            return None
        return round(statistics.median(values), 1)
