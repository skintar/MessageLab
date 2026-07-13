"""Подключение к Telegram и загрузка истории чата."""

from __future__ import annotations

import getpass
import time
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.tl.custom.dialog import Dialog
from telethon.tl.types import Message, PeerChannel, PeerChat, PeerUser, User

from .progress import ProgressCallback, ProgressState, format_duration
from .stats import ChatAnalyzer, ChatStats

PROGRESS_EVERY_N = 100
PROGRESS_MIN_INTERVAL_SEC = 0.4


class TelegramChatAnalyzerService:
    def __init__(
        self,
        api_id: int,
        api_hash: str,
        session_name: str = "tg_analyzer",
        session_dir: str | Path = ".",
    ) -> None:
        self.session_path = str(Path(session_dir) / session_name)
        self.client = TelegramClient(
            self.session_path,
            api_id,
            api_hash,
            sequential_updates=False,
        )
        self._me: User | None = None

    async def connect(
        self,
        phone: str | None = None,
        password: str | None = None,
        code: str | None = None,
    ) -> User:
        await self.client.connect()
        if not await self.client.is_user_authorized():
            if not phone:
                phone = input("Телефон (+7999...): ").strip()
            await self.client.send_code_request(phone)
            if not code:
                code = input("Код из Telegram: ").strip()
            try:
                await self.client.sign_in(phone=phone, code=code)
            except SessionPasswordNeededError:
                if not password:
                    password = getpass.getpass("2FA пароль: ")
                await self.client.sign_in(password=password)

        self._me = await self.client.get_me()
        if not self._me:
            raise RuntimeError("Не удалось получить данные аккаунта")
        return self._me

    async def disconnect(self) -> None:
        await self.client.disconnect()

    async def list_dialogs(self, limit: int = 50) -> list[Dialog]:
        dialogs: list[Dialog] = []
        async for dialog in self.client.iter_dialogs(limit=limit):
            dialogs.append(dialog)
        return dialogs

    async def _find_entity_in_dialogs(self, target_id: int):
        """Ищет чат/пользователя по ID в списке диалогов аккаунта."""
        variants = {target_id, abs(target_id)}

        # Каналы/супергруппы: id вида -100XXXXXXXXXX
        if target_id > 0:
            variants.add(int(f"-100{target_id}"))
        if str(abs(target_id)).startswith("100") and abs(target_id) > 10**12:
            variants.add(int(f"-{abs(target_id)}"))

        async for dialog in self.client.iter_dialogs():
            entity = dialog.entity
            entity_id = getattr(entity, "id", None)
            if dialog.id in variants or entity_id in variants:
                return entity
        return None

    async def resolve_chat(self, chat_ref: str | int):
        ref = str(chat_ref).strip()

        candidates: list = [ref]
        if ref.lstrip("-").isdigit():
            num_id = int(ref)
            candidates.extend(
                [
                    num_id,
                    PeerUser(num_id),
                    PeerChat(num_id),
                    PeerChannel(num_id),
                ]
            )
            if num_id > 0:
                candidates.append(int(f"-100{num_id}"))
            if str(abs(num_id)).startswith("100") and abs(num_id) > 10**12:
                candidates.append(int(f"-{abs(num_id)}"))

        last_error: Exception | None = None
        for candidate in candidates:
            try:
                return await self.client.get_entity(candidate)
            except (ValueError, TypeError, AttributeError) as exc:
                last_error = exc

        if ref.lstrip("-").isdigit():
            entity = await self._find_entity_in_dialogs(int(ref))
            if entity:
                return entity

        hint = (
            f'Не удалось найти чат "{ref}".\n'
            "Попробуйте:\n"
            "  • @username\n"
            '  • имя из списка чатов (--list-chats)\n'
            "  • t.me/username\n"
            "  • числовой id из --list-chats (колонка ID)\n"
            "Переписка должна быть в ваших диалогах."
        )
        if last_error:
            raise ValueError(hint) from last_error
        raise ValueError(hint)

    def _report_progress(
        self,
        on_progress: ProgressCallback | None,
        *,
        phase: str,
        current: int,
        total: int | None,
        started: float,
        label: str = "",
    ) -> None:
        if not on_progress:
            return
        elapsed = time.perf_counter() - started
        speed = current / elapsed if elapsed > 0 else 0.0
        eta = None
        if total and speed > 0 and current < total:
            eta = (total - current) / speed
        on_progress(
            ProgressState(
                phase=phase,  # type: ignore[arg-type]
                current=current,
                total=total,
                elapsed_sec=elapsed,
                speed=speed,
                eta_sec=eta,
                label=label,
            )
        )

    async def analyze_chat(
        self,
        chat_ref: str,
        limit: int | None = None,
        stopwords: set[str] | None = None,
        min_word_length: int = 3,
        top_n: int = 25,
        on_progress: ProgressCallback | None = None,
    ) -> ChatStats:
        if not self._me:
            self._me = await self.client.get_me()

        entity = await self.resolve_chat(chat_ref)
        chat_title = getattr(entity, "title", None) or getattr(entity, "first_name", "Чат")
        chat_id = getattr(entity, "id", 0)

        partner_name = "Собеседник"
        if getattr(entity, "first_name", None):
            partner_name = entity.first_name
            if getattr(entity, "last_name", None):
                partner_name += f" {entity.last_name}"

        my_name = self._me.first_name or "Я"
        if self._me.last_name:
            my_name += f" {self._me.last_name}"

        analyzer = ChatAnalyzer(
            my_id=self._me.id,
            stopwords=stopwords,
            min_word_length=min_word_length,
            top_n=top_n,
        )

        if on_progress:
            if limit:
                label = f"Обработка до {limit:,} сообщений (загрузка + анализ)..."
            else:
                label = "Обработка истории (загрузка + анализ в одном проходе)..."
            on_progress(
                ProgressState(
                    phase="process",
                    current=0,
                    total=limit,
                    elapsed_sec=0.0,
                    speed=0.0,
                    eta_sec=None,
                    label=label,
                )
            )

        started = time.perf_counter()
        last_report = started
        processed = 0

        async for message in self.client.iter_messages(
            entity,
            limit=limit,
            wait_time=0,
        ):
            if not isinstance(message, Message):
                continue

            analyzer.feed(message)
            processed += 1
            now = time.perf_counter()

            if on_progress and (
                processed == 1
                or processed % PROGRESS_EVERY_N == 0
                or now - last_report >= PROGRESS_MIN_INTERVAL_SEC
            ):
                self._report_progress(
                    on_progress,
                    phase="process",
                    current=processed,
                    total=limit,
                    started=started,
                )
                last_report = now

        if on_progress:
            elapsed = time.perf_counter() - started
            speed = processed / elapsed if elapsed > 0 else 0.0
            on_progress(
                ProgressState(
                    phase="finalize",
                    current=processed,
                    total=processed,
                    elapsed_sec=elapsed,
                    speed=speed,
                    eta_sec=0.0,
                    label=f"Финализация {processed:,} сообщений...",
                )
            )

        stats = analyzer.build_stats(
            chat_title=str(chat_title),
            chat_id=int(chat_id),
            partner_name=partner_name,
            my_name=my_name,
        )

        if on_progress:
            elapsed = time.perf_counter() - started
            speed = processed / elapsed if elapsed > 0 else 0.0
            on_progress(
                ProgressState(
                    phase="process",
                    current=processed,
                    total=processed,
                    elapsed_sec=elapsed,
                    speed=speed,
                    eta_sec=0.0,
                    label=(
                        f"Готово: {processed:,} сообщений за {format_duration(elapsed)} "
                        f"({speed:.0f} msg/с)"
                    ),
                )
            )

        return stats
