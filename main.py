#!/usr/bin/env python3
"""CLI: анализ статистики Telegram-чата через user API (Telethon)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table
from rich.text import Text

from analyzer.client import TelegramChatAnalyzerService
from analyzer.progress import ProgressState, make_progress_label
from analyzer.stats import ChatStats, TopItem
from version import __app_name__, __version__

console = Console()
ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Анализатор Telegram-чата: сообщения, стикеры, слова, медиа, активность",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python main.py --chat @username
  python main.py --chat 123456789
  python main.py --chat "Имя контакта" --limit 5000
  python main.py --list-chats
  python main.py --chat @durov --export report.json
        """,
    )

    parser.add_argument("--api-id", type=int, help="API ID с https://my.telegram.org")
    parser.add_argument("--api-hash", help="API Hash с https://my.telegram.org")
    parser.add_argument("--phone", help="Телефон для первого входа (+7999...)")
    parser.add_argument("--password", help="2FA пароль (если включён)")
    parser.add_argument("--session", default="tg_analyzer", help="Имя файла сессии")
    parser.add_argument(
        "--chat",
        default=os.getenv("TELEGRAM_CHAT"),
        help="Чат: @username, числовой id, ссылка t.me/... или имя контакта",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Сколько последних сообщений анализировать (по умолчанию — вся история)",
    )
    parser.add_argument("--list-chats", action="store_true", help="Показать последние чаты")
    parser.add_argument("--list-limit", type=int, default=30, help="Сколько чатов показать")
    parser.add_argument("--top", type=int, default=25, help="Сколько позиций в топах")
    parser.add_argument("--min-word-len", type=int, default=3, help="Мин. длина слова")
    parser.add_argument("--export", help="Сохранить JSON-отчёт в файл")
    parser.add_argument("--export-html", help="Сохранить HTML-отчёт в файл")
    parser.add_argument(
        "--extra-stopwords",
        nargs="*",
        default=[],
        help="Дополнительные стоп-слова",
    )
    parser.add_argument(
        "--wizard",
        "-w",
        action="store_true",
        help="Интерактивный режим (меню)",
    )

    return parser.parse_args()


def load_credentials(args: argparse.Namespace) -> tuple[int, str]:
    load_dotenv()

    api_id = args.api_id or os.getenv("TELEGRAM_API_ID")
    api_hash = args.api_hash or os.getenv("TELEGRAM_API_HASH")

    if not api_id or not api_hash:
        console.print(
            "[red]Нужны TELEGRAM_API_ID и TELEGRAM_API_HASH[/red]\n"
            "Получить: https://my.telegram.org/apps\n"
            "Через .env или флаги --api-id / --api-hash"
        )
        sys.exit(1)

    return int(api_id), str(api_hash)


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{seconds:.0f} сек"
    if seconds < 3600:
        return f"{seconds / 60:.1f} мин"
    return f"{seconds / 3600:.1f} ч"


def format_dt(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d.%m.%Y %H:%M")


def top_table(title: str, items: list[TopItem], extra_col: str | None = None) -> Table:
    table = Table(title=title, box=box.ROUNDED, show_lines=False)
    table.add_column("#", style="dim", width=4)
    table.add_column("Элемент", style="cyan")
    if extra_col:
        table.add_column(extra_col, style="dim")
    table.add_column("Кол-во", justify="right", style="bold green")

    for i, item in enumerate(items, 1):
        row = [str(i), item.label]
        if extra_col:
            row.append(item.extra or "")
        row.append(str(item.count))
        table.add_row(*row)

    return table


def render_overview(stats: ChatStats) -> None:
    overview = Table.grid(padding=(0, 2))
    overview.add_column(style="bold")
    overview.add_column()

    overview.add_row("Чат", stats.chat_title)
    overview.add_row("Собеседник", stats.partner_name)
    overview.add_row("Вы", stats.my_name)
    overview.add_row("Период", f"{format_dt(stats.first_message_at)} → {format_dt(stats.last_message_at)}")
    overview.add_row("Длительность", f"{stats.chat_duration_days:.1f} дн.")
    overview.add_row("Сообщений всего", str(stats.analyzed_messages))
    overview.add_row("Ваших", f"{stats.my_messages} ({stats.my_share_percent}%)")
    overview.add_row("Собеседника", f"{stats.partner_messages} ({stats.partner_share_percent}%)")
    overview.add_row("Служебных", str(stats.service_messages))
    overview.add_row("Пустых", str(stats.empty_messages))
    overview.add_row("Сообщений/день", str(stats.extra.get("messages_per_day", "—")))

    console.print(Panel(overview, title="[bold blue]Общая статистика[/bold blue]", border_style="blue"))


def render_stickers(stats: ChatStats) -> None:
    table = Table(title="Стикеры", box=box.ROUNDED)
    table.add_column("Метрика", style="bold")
    table.add_column("Значение", justify="right", style="green")

    table.add_row("Всего стикеров", str(stats.stickers_total))
    table.add_row("Ваших", str(stats.my_stickers))
    table.add_row("Собеседника", str(stats.partner_stickers))
    table.add_row("На 100 сообщений", f"{stats.extra.get('stickers_per_100_messages', 0)}")
    table.add_row(
        "Самый частый стикер",
        f"{stats.top_sticker.label} ({stats.top_sticker.count})" if stats.top_sticker else "—",
    )
    table.add_row(
        "Самый частый пак",
        f"{stats.top_sticker_pack.label} ({stats.top_sticker_pack.count})" if stats.top_sticker_pack else "—",
    )

    console.print(table)
    if stats.top_stickers:
        console.print(top_table("Топ стикеров", stats.top_stickers[:15]))
    if stats.top_sticker_packs:
        console.print(top_table("Топ стикер-паков", stats.top_sticker_packs[:15]))


def render_words(stats: ChatStats) -> None:
    console.print(top_table("Топ слов — вы", stats.top_words_me[:15]))
    console.print(top_table("Топ слов — собеседник", stats.top_words_partner[:15]))
    console.print(top_table("Топ слов — общий", stats.top_words_all[:15]))

    vocab = Table(title="Словарь", box=box.SIMPLE)
    vocab.add_column("Кто")
    vocab.add_column("Уникальных слов", justify="right")
    vocab.add_row("Вы", str(stats.unique_words_me))
    vocab.add_row("Собеседник", str(stats.unique_words_partner))
    console.print(vocab)


def render_media(stats: ChatStats) -> None:
    table = Table(title="Медиа и контент", box=box.ROUNDED)
    table.add_column("Тип", style="bold")
    table.add_column("Всего", justify="right")
    table.add_column("Вы", justify="right")
    table.add_column("Собеседник", justify="right")

    all_types = sorted(set(stats.media) | set(stats.my_media) | set(stats.partner_media))
    for media_type in all_types:
        table.add_row(
            media_type,
            str(stats.media.get(media_type, 0)),
            str(stats.my_media.get(media_type, 0)),
            str(stats.partner_media.get(media_type, 0)),
        )

    table.add_row("Ссылки", str(stats.links_total), "—", "—")
    table.add_row("Опросы", str(stats.polls_total), "—", "—")
    table.add_row("Контакты", str(stats.contacts_shared), "—", "—")
    table.add_row("Геолокации", str(stats.locations_shared), "—", "—")
    table.add_row("Голосовые", str(stats.voice_messages_total), "—", "—")
    table.add_row("Длит. голосовых", f"{stats.voice_duration_sec} сек", "—", "—")

    console.print(table)


def render_activity(stats: ChatStats) -> None:
    hours = Table(title="Активность по часам", box=box.SIMPLE_HEAD)
    hours.add_column("Час")
    hours.add_column("Сообщений", justify="right")
    hours.add_column("График")

    max_hour = max(stats.messages_by_hour.values()) if stats.messages_by_hour else 1
    for hour in range(24):
        count = stats.messages_by_hour.get(hour, 0)
        bar_len = int(count / max_hour * 20) if max_hour else 0
        hours.add_row(f"{hour:02d}:00", str(count), "█" * bar_len)

    weekdays = Table(title="По дням недели", box=box.SIMPLE_HEAD)
    weekdays.add_column("День")
    weekdays.add_column("Сообщений", justify="right")
    for day, count in stats.messages_by_weekday.items():
        weekdays.add_row(day, str(count))

    extra = Table(title="Поведение", box=box.ROUNDED)
    extra.add_column("Метрика", style="bold")
    extra.add_column("Значение", justify="right")
    extra.add_row("Ночные сообщения (23–06)", f"{stats.night_messages_percent}%")
    extra.add_row("Выходные", f"{stats.weekend_messages_percent}%")
    extra.add_row("Сред. длина — вы", f"{stats.avg_message_length_me} симв.")
    extra.add_row("Сред. длина — собеседник", f"{stats.avg_message_length_partner} симв.")
    extra.add_row("Сред. время ответа — вы", format_duration(stats.avg_response_time_me_sec))
    extra.add_row("Сред. время ответа — собеседник", format_duration(stats.avg_response_time_partner_sec))
    extra.add_row("Медиана ответа — вы", format_duration(stats.median_response_time_me_sec))
    extra.add_row("Медиана ответа — собеседник", format_duration(stats.median_response_time_partner_sec))
    extra.add_row("Ответы (reply)", str(stats.replies_total))
    extra.add_row("Пересланные", str(stats.forwards_total))
    extra.add_row("Отредактированные", str(stats.edited_total))
    extra.add_row("Реакции", str(stats.reactions_total))

    console.print(hours)
    console.print(weekdays)
    console.print(extra)
    if stats.top_active_days:
        console.print(top_table("Самые активные дни", stats.top_active_days[:10]))


def render_emojis_links(stats: ChatStats) -> None:
    if stats.top_emojis_all:
        console.print(top_table("Топ эмодзи — общий", stats.top_emojis_all[:15]))
    if stats.top_domains:
        console.print(top_table("Топ доменов", stats.top_domains[:15]))
    if stats.top_hashtags:
        console.print(top_table("Топ хэштегов", stats.top_hashtags[:15]))
    if stats.top_mentions:
        console.print(top_table("Топ упоминаний", stats.top_mentions[:15]))
    if stats.top_reactions:
        console.print(top_table("Топ реакций", stats.top_reactions[:15]))


def render_report(stats: ChatStats) -> None:
    console.print()
    console.print(
        Panel(
            Text(f"{__app_name__} v{__version__}", justify="center", style="bold magenta"),
            border_style="magenta",
        )
    )
    render_overview(stats)
    render_stickers(stats)
    render_words(stats)
    render_media(stats)
    render_emojis_links(stats)
    render_activity(stats)


def export_html(stats: ChatStats, path: Path) -> None:
    def rows(items: list[TopItem]) -> str:
        return "\n".join(
            f"<tr><td>{i}</td><td>{item.label}</td><td>{item.count}</td></tr>"
            for i, item in enumerate(items, 1)
        )

    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>Отчёт: {stats.chat_title}</title>
  <style>
    body {{ font-family: Segoe UI, sans-serif; margin: 2rem; background: #0f1115; color: #e8eaed; }}
    h1, h2 {{ color: #8ab4f8; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 1.5rem; }}
    th, td {{ border: 1px solid #333; padding: 8px; text-align: left; }}
    th {{ background: #1a1d24; }}
    .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }}
    .card {{ background: #171a21; padding: 1rem; border-radius: 8px; }}
  </style>
</head>
<body>
  <h1>Анализ чата: {stats.chat_title}</h1>
  <div class="grid">
    <div class="card"><b>Всего сообщений</b><br>{stats.analyzed_messages}</div>
    <div class="card"><b>Ваших</b><br>{stats.my_messages} ({stats.my_share_percent}%)</div>
    <div class="card"><b>Собеседника</b><br>{stats.partner_messages} ({stats.partner_share_percent}%)</div>
    <div class="card"><b>Стикеров</b><br>{stats.stickers_total}</div>
  </div>

  <h2>Топ слов</h2>
  <table><tr><th>#</th><th>Слово</th><th>Кол-во</th></tr>{rows(stats.top_words_all)}</table>

  <h2>Топ стикеров</h2>
  <table><tr><th>#</th><th>Стикер</th><th>Кол-во</th></tr>{rows(stats.top_stickers)}</table>

  <h2>Топ стикер-паков</h2>
  <table><tr><th>#</th><th>Пак</th><th>Кол-во</th></tr>{rows(stats.top_sticker_packs)}</table>
</body>
</html>"""
    path.write_text(html, encoding="utf-8")


def _create_service(session: str = "tg_analyzer") -> TelegramChatAnalyzerService:
    load_dotenv()
    api_id = os.getenv("TELEGRAM_API_ID")
    api_hash = os.getenv("TELEGRAM_API_HASH")
    if not api_id or not api_hash:
        raise ValueError(
            "Не настроены API ключи.\n"
            "Запустите SETUP.bat или wizard.py для первичной настройки."
        )
    return TelegramChatAnalyzerService(
        api_id=int(api_id),
        api_hash=str(api_hash),
        session_name=session,
        session_dir=ROOT,
    )


async def run_list_chats(list_limit: int = 30) -> None:
    phone = os.getenv("TELEGRAM_PHONE")
    password = os.getenv("TELEGRAM_PASSWORD")
    code = os.getenv("TELEGRAM_CODE")
    service = _create_service()

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            task = progress.add_task("Подключение...", total=1)
            me = await service.connect(phone=phone, password=password, code=code)
            progress.update(task, completed=1, description=f"Вошли как {me.first_name}")
            dialogs = await service.list_dialogs(limit=list_limit)

        table = Table(title="Ваши чаты", box=box.ROUNDED)
        table.add_column("#", style="dim", width=4)
        table.add_column("Название", style="cyan")
        table.add_column("ID", style="dim")
        table.add_column("Непрочит.", justify="right")
        for i, d in enumerate(dialogs, 1):
            table.add_row(str(i), d.name or "Без имени", str(d.id), str(d.unread_count))
        console.print(table)
    finally:
        await service.disconnect()


async def run_analyze(
    chat_ref: str,
    limit: int | None = None,
    top_n: int = 25,
    min_word_len: int = 3,
    extra_stopwords: list[str] | None = None,
    export: str | None = None,
    export_html_path: str | None = None,
) -> ChatStats:
    phone = os.getenv("TELEGRAM_PHONE")
    password = os.getenv("TELEGRAM_PASSWORD")
    code = os.getenv("TELEGRAM_CODE")
    service = _create_service()

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(bar_width=40),
            TaskProgressColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=console,
            refresh_per_second=4,
        ) as progress:
            connect_task = progress.add_task("Подключение к Telegram...", total=1)
            me = await service.connect(phone=phone, password=password, code=code)
            progress.update(connect_task, completed=1, description=f"Вошли как {me.first_name}")

            process_task = progress.add_task("Обработка чата...", total=limit)

            def on_progress(state: ProgressState) -> None:
                label = make_progress_label(state)
                if state.phase in ("process", "finalize", "fetch"):
                    if state.total:
                        progress.update(
                            process_task,
                            description=label,
                            completed=state.current,
                            total=state.total,
                        )
                    else:
                        progress.update(
                            process_task,
                            description=label,
                            completed=None,
                            total=None,
                        )

            stats = await service.analyze_chat(
                chat_ref=chat_ref,
                limit=limit,
                stopwords=set(extra_stopwords) if extra_stopwords else None,
                min_word_length=min_word_len,
                top_n=top_n,
                on_progress=on_progress,
            )
            progress.update(
                process_task,
                completed=stats.total_messages,
                total=stats.total_messages,
                description=f"Готово: {stats.total_messages:,} сообщений",
            )

        render_report(stats)

        if export:
            out = Path(export)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(
                json.dumps(stats.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            console.print(f"\n[green]JSON сохранён:[/green] {out.resolve()}")

        if export_html_path:
            out = Path(export_html_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            export_html(stats, out)
            console.print(f"[green]HTML сохранён:[/green] {out.resolve()}")

        return stats
    finally:
        await service.disconnect()


async def run() -> None:
    args = parse_args()

    if args.wizard:
        from wizard import main as wizard_main

        wizard_main()
        return

    api_id, api_hash = load_credentials(args)

    phone = args.phone or os.getenv("TELEGRAM_PHONE")
    password = args.password or os.getenv("TELEGRAM_PASSWORD")
    code = os.getenv("TELEGRAM_CODE")

    if args.list_chats:
        await run_list_chats(list_limit=args.list_limit)
        return

    if not args.chat:
        console.print(
            f"[yellow]Чат не указан. Запустите [bold]{__app_name__}[/bold] с --wizard или START.bat[/yellow]"
        )
        sys.exit(1)

    await run_analyze(
        chat_ref=args.chat,
        limit=args.limit,
        top_n=args.top,
        min_word_len=args.min_word_len,
        extra_stopwords=args.extra_stopwords,
        export=args.export,
        export_html_path=args.export_html,
    )


def main() -> None:
    load_dotenv()
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        console.print("\n[yellow]Прервано пользователем[/yellow]")
        sys.exit(130)
    except ValueError as exc:
        console.print(f"\n[red]{exc}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    main()
