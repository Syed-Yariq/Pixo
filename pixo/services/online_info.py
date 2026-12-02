"""Optional background fetchers for Weather (Open-Meteo) and Lyrics (LRCLib)."""

from __future__ import annotations

import re
import threading
from typing import List, Optional, Tuple

import requests
from PyQt6.QtCore import QObject, pyqtSignal


_WMO_ICONS = {
    0: "Clear",
    1: "Mostly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Fog",
    51: "Drizzle",
    53: "Drizzle",
    55: "Drizzle",
    61: "Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Showers",
    81: "Showers",
    82: "Storm",
    95: "Thunderstorm",
}


class OnlineInfoService(QObject):
    weather_updated = pyqtSignal(str, str)  # temp_str, summary
    lyrics_updated = pyqtSignal(str, list)  # track_key, List[Tuple[int_sec, str]]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_lyric_key = ""

    def fetch_weather(self, city: str = "") -> None:
        threading.Thread(target=self._weather_worker, args=(city,), daemon=True).start()

    def _weather_worker(self, city: str) -> None:
        try:
            lat = lon = None
            place = city.strip()
            if place:
                geo = requests.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": place, "count": 1, "language": "en"},
                    timeout=5,
                ).json()
                results = geo.get("results") or []
                if results:
                    lat = results[0]["latitude"]
                    lon = results[0]["longitude"]
                    place = results[0].get("name", place)
            if lat is None or lon is None:
                ipinfo = requests.get("https://ipapi.co/json/", timeout=5).json()
                lat = ipinfo.get("latitude")
                lon = ipinfo.get("longitude")
                place = ipinfo.get("city") or "Local"
            if lat is None or lon is None:
                return
            w = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lat, "longitude": lon, "current_weather": "true"},
                timeout=5,
            ).json()
            cw = w.get("current_weather") or {}
            temp = cw.get("temperature")
            code = int(cw.get("weathercode", 0))
            if temp is not None:
                cond = _WMO_ICONS.get(code, "Mild")
                self.weather_updated.emit(f"{round(float(temp))}°C", f"{place} · {cond}")
        except Exception:
            pass

    def fetch_lyrics(self, title: str, artist: str) -> None:
        clean_title = re.sub(r"\s*[\(\[].*?[\)\]]", "", title or "").strip()
        clean_artist = (artist or "").split(",")[0].strip()
        key = f"{clean_title}|{clean_artist}"
        if not clean_title or key == self._last_lyric_key:
            return
        self._last_lyric_key = key
        threading.Thread(
            target=self._lyrics_worker,
            args=(f"{title}|{artist}", clean_title, clean_artist),
            daemon=True,
        ).start()

    def _lyrics_worker(self, track_key: str, title: str, artist: str) -> None:
        try:
            params = {"track_name": title}
            if artist:
                params["artist_name"] = artist
            resp = requests.get("https://lrclib.net/api/get", params=params, timeout=5)
            if resp.status_code != 200:
                search = requests.get(
                    "https://lrclib.net/api/search",
                    params={"q": f"{artist} {title}".strip()},
                    timeout=5,
                )
                if search.status_code != 200:
                    self.lyrics_updated.emit(track_key, [])
                    return
                items = search.json() or []
                data = items[0] if items else {}
            else:
                data = resp.json() or {}

            synced = data.get("syncedLyrics") or ""
            lines: List[Tuple[int, str]] = []
            if synced:
                for raw in synced.splitlines():
                    m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)", raw.strip())
                    if m:
                        sec = int(m.group(1)) * 60 + int(float(m.group(2)))
                        txt = m.group(3).strip()
                        if txt:
                            lines.append((sec, txt))
            elif data.get("plainLyrics"):
                for i, line in enumerate(data["plainLyrics"].splitlines()[:40]):
                    if line.strip():
                        lines.append((i * 4, line.strip()))
            self.lyrics_updated.emit(track_key, lines)
        except Exception:
            self.lyrics_updated.emit(track_key, [])
