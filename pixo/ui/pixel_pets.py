"""Animated pixel-art companions rendered crisply via QPainter."""

from __future__ import annotations

from typing import Dict, List

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget


# Each sprite is a 10x10 character grid with 2 animation frames (idle + bounce/blink)
_PALETTES: Dict[str, Dict[str, str]] = {
    "cat": {
        "O": "#F59E0B",  # orange fur
        "D": "#B45309",  # dark stripe
        "E": "#111827",  # eyes
        "P": "#F472B6",  # nose/ears
        "W": "#FEF3C7",  # belly/muzzle
    },
    "robot": {
        "B": "#60A5FA",  # body blue
        "S": "#94A3B8",  # steel
        "C": "#22D3EE",  # glowing visor
        "D": "#1E293B",  # dark visor
        "A": "#F43F5E",  # antenna tip
    },
    "ghost": {
        "W": "#F8FAFC",  # sheet
        "S": "#CBD5E1",  # shade
        "E": "#0F172A",  # eyes
        "P": "#FB7185",  # blush
    },
    "axolotl": {
        "P": "#F9A8D4",  # body pink
        "G": "#EC4899",  # gills
        "E": "#1E1B4B",  # eyes
        "W": "#FCE7F3",  # belly
    },
}

_SPRITES: Dict[str, List[List[str]]] = {
    "cat": [
        [
            ".O......O.",
            ".OP....PO.",
            ".OOOOOOOO.",
            "OOEOOOEOOO",
            "OOOWPPWOOO",
            ".OOOOOOOO.",
            ".OODDDDDO.",
            ".OOOOOOOO.",
            ".OO....OO.",
            "..........",
        ],
        [
            "..........",
            ".O......O.",
            ".OP....PO.",
            ".OOOOOOOO.",
            "OO-OOO-OOO",
            "OOOWPPWOOO",
            ".OOOOOOOO.",
            ".OODDDDDO.",
            ".OO....OO.",
            ".O......O.",
        ],
    ],
    "robot": [
        [
            "....AA....",
            "....SS....",
            ".BBBBBBBB.",
            ".BDDDDDDB.",
            ".BDCCDCCB.",
            ".BDDDDDDB.",
            ".SSSSSSSS.",
            ".BBBBBBBB.",
            "..BB..BB..",
            "..........",
        ],
        [
            "....CC....",
            "....SS....",
            ".BBBBBBBB.",
            ".BDDDDDDB.",
            ".BDC..CCB.",
            ".BDDDDDDB.",
            ".SSSSSSSS.",
            ".BBBBBBBB.",
            "..BB..BB..",
            "..........",
        ],
    ],
    "ghost": [
        [
            "...WWWW...",
            "..WWWWWW..",
            ".WWWWWWWW.",
            ".WWEWWWEW.",
            ".WPWWWWPW.",
            ".WWWWWWWW.",
            ".WWWWWWWW.",
            ".WW.WW.WW.",
            ".W..SS..W.",
            "..........",
        ],
        [
            "..........",
            "...WWWW...",
            "..WWWWWW..",
            ".WWWWWWWW.",
            ".WWEWWWEW.",
            ".WPWWWWPW.",
            ".WWWWWWWW.",
            ".WWWWWWWW.",
            ".W..WW..W.",
            "....SS....",
        ],
    ],
    "axolotl": [
        [
            "G........G",
            "GG.PPPP.GG",
            ".GPPPPPPPG",
            "GGPEPPPEPG",
            ".GPPWWPPPG",
            "..PPPPPP..",
            "..PWWWWP..",
            "..PPPPPP..",
            "..PP..PP..",
            "..........",
        ],
        [
            "..........",
            "G........G",
            "GG.PPPP.GG",
            ".GPPPPPPPG",
            "GGP-PPP-PG",
            ".GPPWWPPPG",
            "..PPPPPP..",
            "..PWWWWP..",
            "..PP..PP..",
            "..........",
        ],
    ],
}

PET_LABELS = {
    "cat": "Pixel Cat",
    "robot": "Byte Bot",
    "ghost": "Boo Pixel",
    "axolotl": "Pink Axolotl",
    "none": "None",
}


class PixelPetWidget(QWidget):
    def __init__(self, pet_id: str = "cat", px_size: int = 20, parent=None) -> None:
        super().__init__(parent)
        self._pet_id = pet_id
        self._frame = 0
        self._music_mode = False
        self.setFixedSize(px_size, px_size)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(520)

    def set_pet(self, pet_id: str) -> None:
        self._pet_id = pet_id
        self.setVisible(pet_id != "none")
        self.update()

    def set_music_mode(self, active: bool) -> None:
        if self._music_mode != active:
            self._music_mode = active
            self._timer.setInterval(260 if active else 520)

    def _tick(self) -> None:
        self._frame = (self._frame + 1) % 2
        if self.isVisible():
            self.update()

    def paintEvent(self, event) -> None:
        if self._pet_id not in _SPRITES:
            return
        frames = _SPRITES[self._pet_id]
        palette = _PALETTES[self._pet_id]
        grid = frames[self._frame % len(frames)]

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)

        rows = len(grid)
        cols = len(grid[0])
        cell = max(1, min(self.width() // cols, self.height() // rows))
        ox = (self.width() - cols * cell) // 2
        oy = (self.height() - rows * cell) // 2

        for r, row in enumerate(grid):
            for c, ch in enumerate(row):
                if ch == "." or ch not in palette:
                    continue
                color_hex = palette[ch]
                if ch == "-" and "E" in palette:
                    color_hex = palette["E"]
                    painter.setBrush(QColor(color_hex))
                    painter.drawRect(ox + c * cell, oy + r * cell + cell // 2, cell, max(1, cell // 2))
                    continue
                painter.setBrush(QColor(color_hex))
                painter.drawRect(ox + c * cell, oy + r * cell, cell, cell)
        painter.end()
