"""Local AI usage scanner for Claude Code, Codex CLI, Gemini/Antigravity, and Ollama."""

from __future__ import annotations

import datetime
import json
import os
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from PyQt6.QtCore import QObject, pyqtSignal


@dataclass
class ProviderUsage:
    name: str
    installed: bool = False
    today_tokens: int = 0
    week_tokens: int = 0
    today_msgs: int = 0
    week_msgs: int = 0
    sessions_today: int = 0
    top_model: str = ""
    est_cost_usd: float = 0.0
    status_note: str = "Not detected"


@dataclass
class AIUsageSnapshot:
    claude: ProviderUsage = field(default_factory=lambda: ProviderUsage("Claude"))
    codex: ProviderUsage = field(default_factory=lambda: ProviderUsage("Codex"))
    gemini: ProviderUsage = field(default_factory=lambda: ProviderUsage("Gemini / AGY"))
    ollama_models: List[str] = field(default_factory=list)
    updated_str: str = ""


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


class AIUsageService(QObject):
    usage_updated = pyqtSignal(object)  # AIUsageSnapshot

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._busy = False

    def refresh_async(self) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        try:
            snap = AIUsageSnapshot()
            snap.claude = self._scan_claude()
            snap.codex = self._scan_codex()
            snap.gemini = self._scan_gemini()
            snap.ollama_models = self._check_ollama()
            snap.updated_str = time.strftime("%I:%M %p").lstrip("0")
            self.usage_updated.emit(snap)
        finally:
            self._busy = False

    @staticmethod
    def _today_and_week_cutoffs() -> tuple[float, float, str]:
        now = datetime.datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week_start = (now - datetime.timedelta(days=6)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()
        return today_start, week_start, now.strftime("%Y-%m-%d")

    def _scan_claude(self) -> ProviderUsage:
        u = ProviderUsage("Claude")
        home = Path.home()
        claude_dir = home / ".claude"
        try:
            if not claude_dir.exists():
                return u
        except OSError:
            return u

        u.installed = True
        today_ts, week_ts, today_iso = self._today_and_week_cutoffs()
        model_counts: Dict[str, int] = {}
        seen_today_files = 0

        # 1) Parse stats-cache.json if present (fast aggregate)
        stats_file = claude_dir / "stats-cache.json"
        try:
            if stats_file.exists():
                data = json.loads(stats_file.read_text(encoding="utf-8", errors="ignore"))
                daily = data.get("dailyActivity") or []
                for entry in daily:
                    if entry.get("date") == today_iso:
                        u.today_msgs = int(entry.get("messageCount", 0) or 0)
                        u.sessions_today = int(entry.get("sessionCount", 0) or 0)
        except Exception:
            pass

        # 2) Scan recent JSONL session logs under ~/.claude/projects
        proj_dir = claude_dir / "projects"
        try:
            if proj_dir.exists():
                for jf in proj_dir.rglob("*.jsonl"):
                    try:
                        mtime = jf.stat().st_mtime
                        if mtime < week_ts:
                            continue
                        if mtime >= today_ts:
                            seen_today_files += 1
                        with jf.open("r", encoding="utf-8", errors="ignore") as f:
                            for line in f:
                                if '"usage"' not in line:
                                    continue
                                try:
                                    rec = json.loads(line)
                                except Exception:
                                    continue
                                msg = rec.get("message") or rec
                                usage = msg.get("usage")
                                if not isinstance(usage, dict):
                                    continue
                                inp = int(usage.get("input_tokens", 0) or 0)
                                out = int(usage.get("output_tokens", 0) or 0)
                                cache_r = int(usage.get("cache_read_input_tokens", 0) or 0)
                                cache_c = int(usage.get("cache_creation_input_tokens", 0) or 0)
                                tot = inp + out + cache_r + cache_c
                                if tot <= 0:
                                    continue

                                ts_str = rec.get("timestamp") or ""
                                is_today = mtime >= today_ts
                                if isinstance(ts_str, str) and len(ts_str) >= 10:
                                    is_today = ts_str[:10] == today_iso

                                u.week_tokens += tot
                                u.week_msgs += 1
                                if is_today:
                                    u.today_tokens += tot
                                    u.today_msgs += 1
                                    # Rough blended Sonnet-equivalent API estimate
                                    u.est_cost_usd += (inp * 3.0 + out * 15.0 + cache_c * 3.75 + cache_r * 0.30) / 1_000_000

                                mdl = str(msg.get("model") or rec.get("model") or "")
                                if mdl:
                                    short = mdl.replace("claude-", "").split("-202")[0]
                                    model_counts[short] = model_counts.get(short, 0) + 1
                    except OSError:
                        continue
        except OSError:
            pass

        u.sessions_today = max(u.sessions_today, seen_today_files)
        if model_counts:
            u.top_model = max(model_counts.items(), key=lambda kv: kv[1])[0]
        u.status_note = (
            f"{u.sessions_today} session(s) today"
            if u.week_tokens > 0 or u.sessions_today > 0
            else "No recent logs"
        )
        return u

    def _scan_codex(self) -> ProviderUsage:
        u = ProviderUsage("Codex")
        codex_dir = Path.home() / ".codex" / "sessions"
        try:
            if not codex_dir.exists():
                return u
        except OSError:
            return u

        u.installed = True
        today_ts, week_ts, _ = self._today_and_week_cutoffs()
        try:
            for jf in codex_dir.rglob("*.jsonl"):
                try:
                    mtime = jf.stat().st_mtime
                    if mtime < week_ts:
                        continue
                    is_today = mtime >= today_ts
                    if is_today:
                        u.sessions_today += 1
                    with jf.open("r", encoding="utf-8", errors="ignore") as f:
                        for line in f:
                            if "total_tokens" not in line:
                                continue
                            try:
                                rec = json.loads(line)
                            except Exception:
                                continue
                            info = (rec.get("payload") or {}).get("info") or rec.get("info") or {}
                            tu = info.get("last_token_usage") or info.get("total_token_usage") or {}
                            tot = int(tu.get("total_tokens", 0) or 0)
                            if tot > 0:
                                u.week_tokens += tot
                                u.week_msgs += 1
                                if is_today:
                                    u.today_tokens += tot
                                    u.today_msgs += 1
                except OSError:
                    continue
        except OSError:
            pass

        u.status_note = f"{u.sessions_today} session(s) today" if u.installed else "Not detected"
        return u

    def _scan_gemini(self) -> ProviderUsage:
        u = ProviderUsage("Gemini / AGY")
        gemini_dir = Path.home() / ".gemini"
        try:
            if not gemini_dir.exists():
                return u
        except OSError:
            return u

        u.installed = True
        today_ts, week_ts, _ = self._today_and_week_cutoffs()
        brain_dir = gemini_dir / "antigravity" / "brain"
        try:
            if brain_dir.exists():
                for sub in brain_dir.iterdir():
                    try:
                        if not sub.is_dir():
                            continue
                        mtime = sub.stat().st_mtime
                        if mtime >= week_ts:
                            u.week_msgs += 1
                        if mtime >= today_ts:
                            u.sessions_today += 1
                    except OSError:
                        continue
        except OSError:
            pass
        u.status_note = f"{u.sessions_today} active today · {u.week_msgs} this week"
        return u

    def _check_ollama(self) -> List[str]:
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=0.35) as resp:
                if getattr(resp, "status", 200) == 200:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                    models = payload.get("models") or []
                    return [str(m.get("name", "")) for m in models if m.get("name")]
        except Exception:
            pass
        return []
