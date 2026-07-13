"""Колбэки прогресса загрузки и анализа."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

Phase = Literal["estimate", "fetch", "analyze", "process", "finalize"]


@dataclass
class ProgressState:
    phase: Phase
    current: int
    total: int | None
    elapsed_sec: float
    speed: float
    eta_sec: float | None
    label: str = ""


ProgressCallback = Callable[[ProgressState], None]


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{seconds:.0f} сек"
    if seconds < 3600:
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes}м {secs:02d}с"
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    return f"{hours}ч {minutes:02d}м"


def make_progress_label(state: ProgressState) -> str:
    if state.label:
        return state.label

    if state.phase == "process":
        if state.total:
            percent = state.current / state.total * 100
            return (
                f"Обработано: {state.current:,} / {state.total:,} ({percent:.1f}%) | "
                f"{state.speed:.0f} msg/с | прошло: {format_duration(state.elapsed_sec)} | "
                f"осталось: ~{format_duration(state.eta_sec)}"
            )
        return (
            f"Обработано: {state.current:,} | {state.speed:.0f} msg/с | "
            f"прошло: {format_duration(state.elapsed_sec)}"
        )

    if state.phase == "finalize":
        return state.label or f"Финализация: {state.current:,} сообщений..."

    if state.phase == "fetch":
        if state.total:
            percent = state.current / state.total * 100 if state.total else 0
            return (
                f"Загрузка: {state.current:,} / {state.total:,} ({percent:.1f}%) | "
                f"{state.speed:.0f} msg/с | прошло: {format_duration(state.elapsed_sec)} | "
                f"осталось: ~{format_duration(state.eta_sec)}"
            )
        return (
            f"Загружено: {state.current:,} | {state.speed:.0f} msg/с | "
            f"прошло: {format_duration(state.elapsed_sec)}"
        )

    if state.phase == "analyze":
        if state.total:
            percent = state.current / state.total * 100 if state.total else 0
            return (
                f"Анализ: {state.current:,} / {state.total:,} ({percent:.1f}%) | "
                f"прошло: {format_duration(state.elapsed_sec)} | "
                f"осталось: ~{format_duration(state.eta_sec)}"
            )
        return f"Анализ: {state.current:,} | прошло: {format_duration(state.elapsed_sec)}"

    return state.label
