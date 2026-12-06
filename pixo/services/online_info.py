"""Optional background fetchers for Weather (Open-Meteo + IP geolocation) and Lyrics (LRCLib)."""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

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

_HEADERS = {"User-Agent": "PixoDesktop/1.0"}


def _http_get_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: float = 5.0) -> Tuple[int, Any]:
    if params:
        qs = urllib.parse.urlencode(params)
        url = f"{url}{'&' if '?' in url else '?'}{qs}"
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        body = resp.read().decode("utf-8", errors="replace")
        return status, json.loads(body) if body else {}


class OnlineInfoService(QObject):
    weather_updated = pyqtSignal(str, str)  # temp_str ("21°"), summary ("Clear · H 29° L 19°")
    lyrics_updated = pyqtSignal(str, list)  # track_key, List[Tuple[int_sec, str]]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_lyric_key = ""

    def fetch_weather(self, city: str = "") -> None:
        threading.Thread(target=self._weather_worker, args=(city,), daemon=True).start()

    @staticmethod
    def _geolocate_ip() -> Tuple[Optional[float], Optional[float], str]:
        # 1) ip-api.com (no key, reliable)
        try:
            _, r = _http_get_json("http://ip-api.com/json/?fields=status,city,lat,lon", timeout=5)
            if r.get("status") == "success" and r.get("lat") is not None:
                return float(r["lat"]), float(r["lon"]), str(r.get("city") or "Local")
        except Exception:
            pass

        # 2) ipwho.is fallback
        try:
            _, r = _http_get_json("https://ipwho.is/", timeout=5)
            if r.get("success", True) and r.get("latitude") is not None:
                return float(r["latitude"]), float(r["longitude"]), str(r.get("city") or "Local")
        except Exception:
            pass
        return None, None, "Local"

    def _weather_worker(self, city: str) -> None:
        try:
            lat = lon = None
            place = city.strip()
            if place:
                _, geo = _http_get_json(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": place, "count": 1, "language": "en"},
                    timeout=5,
                )
                results = geo.get("results") or []
                if results:
                    lat = float(results[0]["latitude"])
                    lon = float(results[0]["longitude"])
                    place = str(results[0].get("name", place))

            if lat is None or lon is None:
                lat, lon, detected = self._geolocate_ip()
                if not place:
                    place = detected

            if lat is None or lon is None:
                return

            _, w = _http_get_json(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min",
                    "timezone": "auto",
                    "forecast_days": 1,
                },
                timeout=5,
            )

            cur = w.get("current") or {}
            temp = cur.get("temperature_2m")
            code = int(cur.get("weather_code", 0) or 0)
            daily = w.get("daily") or {}
            hi_list = daily.get("temperature_2m_max") or []
            lo_list = daily.get("temperature_2m_min") or []

            if temp is not None:
                cond = _WMO_ICONS.get(code, "Mild")
                hl = ""
                if hi_list and lo_list and hi_list[0] is not None and lo_list[0] is not None:
                    hl = f"  H {round(float(hi_list[0]))}° L {round(float(lo_list[0]))}°"
                summary = f"{place} · {cond}{hl}"
                self.weather_updated.emit(f"{round(float(temp))}°", summary)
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
            data = {}
            try:
                status, resp_data = _http_get_json("https://lrclib.net/api/get", params=params, timeout=5)
                if status == 200 and isinstance(resp_data, dict):
                    data = resp_data
            except Exception:
                pass
            if not data:
                status, items = _http_get_json(
                    "https://lrclib.net/api/search",
                    params={"q": f"{artist} {title}".strip()},
                    timeout=5,
                )
                if status != 200 or not isinstance(items, list):
                    self.lyrics_updated.emit(track_key, [])
                    return
                data = items[0] if items else {}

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
