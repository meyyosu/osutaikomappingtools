"""Front page UI components."""

import os
import sys
import webbrowser
import tkinter as tk
from tkinter import ttk
from .base import (
    BaseToolFrame,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_CARD_BG,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
)
from .widgets import (
    _render_gradient_text,
)


# =============================================================================
class FrontPage(BaseToolFrame):
    """Splash screen shown once at launch (see App.__init__ ->
    show_frame("front")). Not in SIDEBAR_ITEMS/sidebar_buttons, so it has no
    nav button and no highlight state — the only way to see it again is to
    restart the app."""

    CREDIT_URL = ("https://www.deviantart.com/shingaishima/art/"
                  "Taiko-no-Tatsujin-Don-and-Katsu-618160106")

    def __init__(self, master, app):
        super().__init__(master, app)

        # This screen's canvas/body normally inherit the default ttk frame
        # background (see BaseToolFrame) — overridden here, and only here,
        # to the FrontPage-specific light card palette (FRONT_* above).
        self._scroll_canvas.configure(bg=FRONT_BG)
        self._scrollbar.configure(bg=FRONT_BG)
        ttk.Style().configure("FrontBody.TFrame", background=FRONT_BG)
        self.body.configure(style="FrontBody.TFrame")

        footer = tk.Frame(self.body, bg=FRONT_BG)
        footer.pack(side="bottom", pady=(0, 24))
        card = tk.Frame(footer, bg=FRONT_CARD_BG, highlightthickness=1,
                         highlightbackground=FRONT_BORDER, highlightcolor=FRONT_BORDER)
        card.pack()
        credit_row = tk.Frame(card, bg=FRONT_CARD_BG)
        credit_row.pack(padx=28, pady=(16, 2))
        tk.Label(credit_row, text="From Amasugi! ❤ ", bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        credit_link = tk.Label(credit_row, text="App Icon", font=("Segoe UI", 10, "underline"),
                                bg=FRONT_CARD_BG, fg="#4f46e5", cursor="hand2")
        credit_link.pack(side="left")
        credit_link.bind("<Button-1>", lambda e: webbrowser.open(self.CREDIT_URL))
        tk.Label(card, text=f"App Version: {getattr(app, 'app_version', '?')}",
                 bg=FRONT_CARD_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9)).pack(pady=(0, 16))

        content = tk.Frame(self.body, bg=FRONT_BG)
        content.pack(expand=True, pady=(40, 0))

        logo = self._load_logo_image()
        if logo is not None:
            self._logo_image = logo  # kept alive on self, not just this scope
            tk.Label(content, image=logo, bg=FRONT_BG).pack(pady=(0, 24))

        title_image = _render_gradient_text("osu!taiko Mapping Tools", font_size=30)
        if title_image is not None:
            self._title_image = title_image  # kept alive on self
            tk.Label(content, image=title_image, bg=FRONT_BG).pack()
        else:
            tk.Label(content, text="osu!taiko Mapping Tools", bg=FRONT_BG, fg=FRONT_TEXT,
                      font=("Segoe UI", 26, "bold")).pack()

        tk.Label(content, text="Made by osu!taiko mapper, for osu!taiko mappers",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 12)).pack(pady=(8, 0))
        tk.Label(content, text="────  ✦  ────",
                 bg=FRONT_BG, fg=FRONT_BORDER, font=("Segoe UI", 10)).pack(pady=(10, 0))

    def _load_logo_image(self):
        """icon.png doubles as the app's window/taskbar icon (see
        App._set_app_icon) and the splash mascot art — same base_dir
        resolution (sys._MEIPASS under PyInstaller, the parent app folder from
        source) so it resolves correctly in both a frozen build and a
        source run. Downscaled via Pillow (already a hard dependency) for a
        smoother result than tk.PhotoImage's integer-only subsample/zoom."""
        try:
            from PIL import Image, ImageTk
            base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            icon_path = os.path.join(base_dir, "icon.png")
            img = Image.open(icon_path).convert("RGBA")
            img.thumbnail((220, 220), Image.LANCZOS)
            return ImageTk.PhotoImage(img)
        except Exception:
            return None
