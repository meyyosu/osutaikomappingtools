"""Chrome components for the application shell."""

import os
import sys
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont
from .constants import (
    UI_ACCENT,
    UI_ACCENT_HOVER,
    UI_BG,
    UI_BORDER,
    UI_SOFT,
    UI_SOFT_HOVER,
    UI_TEXT,
    UI_TEXT_MUTED,
)
from .helpers import (
    _add_tooltip,
    _truncate_to_width,
)


class ChromeMixin:
    _UNFOCUS_EXEMPT_TYPES = (tk.Entry, tk.Spinbox, tk.Text, ttk.Entry, ttk.Spinbox, ttk.Combobox)

    def _on_global_click_unfocus(self, event):
        """Clicking anywhere that isn't itself a text-entry-like widget
        clears focus off whatever entry/spinbox/text field currently has
        it, so a click elsewhere in the window doesn't leave a field
        looking focused (blinking cursor, selection highlight, etc.)."""
        widget = event.widget
        # A dropdown can destroy its popup during the widget's click handler;
        # the later app-wide handler then receives its old Tcl path as a string.
        if not isinstance(widget, tk.Misc):
            return
        if isinstance(widget, self._UNFOCUS_EXEMPT_TYPES):
            return
        try:
            widget.focus_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    def _set_app_icon(self):
        """Sets the window/taskbar icon from icon.png in the parent app folder.
        iconphoto works cross-platform (Tk 8.6+ loads PNG natively); on
        Windows the packaged .exe additionally gets icon.ico baked in at
        build time via PyInstaller's --icon flag (see build_exe.bat) for
        the taskbar/file-explorer icon before the window even opens.
        sys._MEIPASS is where PyInstaller's --onefile mode extracts
        bundled data files to at runtime — falls back to the parent app
        folder when just running from source."""
        try:
            base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            icon_path = os.path.join(base_dir, "icon.png")
            self._icon_image = tk.PhotoImage(file=icon_path)  # kept alive on self
            self.iconphoto(True, self._icon_image)
        except (tk.TclError, OSError):
            pass  # missing/unreadable icon file — not worth failing startup over

    def _scale_up_fonts(self, size=14):
        """Sets the default UI text size app-wide. Tk's named fonts
        (TkDefaultFont, TkTextFont, ...) are what most ttk widgets — Label,
        Button, Checkbutton, Entry, Combobox, Spinbox — use internally
        unless a widget sets its own explicit font, so changing these
        cascades everywhere at once instead of having to touch every
        individual widget. Widgets that set an explicit literal font (tool
        headers, the sidebar, tooltips, etc.) don't pick this up live —
        those need a restart to match."""
        import tkinter.font as tkfont
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkFixedFont"):
            try:
                tkfont.nametofont(name).configure(size=size)
            except tk.TclError:
                pass

    def _make_icon_button(self, parent, text, command, font=("Segoe UI Emoji", 11)):
        """Small flat square icon button matching the shell's light-gray
        pill styling (search box, "Now Selecting" pill, sidebar)."""
        return tk.Button(parent, text=text, command=command, font=font,
                          bg=UI_SOFT, activebackground=UI_SOFT_HOVER,
                          fg=UI_TEXT, activeforeground=UI_TEXT,
                          relief="flat", bd=0, cursor="hand2",
                          width=3, height=1, padx=2, pady=6)

    def _make_accent_button(self, parent, text, command):
        """Prominent filled indigo pill button - "Start Indexing" /
        "Index Full Library", the shell's one primary call-to-action."""
        return tk.Button(parent, text=text, command=command,
                          font=("Segoe UI", 11, "bold"),
                          bg=UI_ACCENT, activebackground=UI_ACCENT_HOVER,
                          fg="#ffffff", activeforeground="#ffffff",
                          relief="flat", bd=0, cursor="hand2",
                          padx=16, pady=8)

    def _build_titlebar(self):
        bar = tk.Frame(self, bg=UI_BG)
        bar.pack(side="top", fill="x")

        search_wrap = tk.Frame(bar, bg=UI_SOFT, highlightthickness=1,
                                highlightbackground=UI_BORDER, highlightcolor=UI_BORDER)
        search_wrap.pack(side="left", padx=(14, 8), pady=13)

        self.search_var = tk.StringVar(value="Search osu! map...")
        search_entry = tk.Entry(search_wrap, width=20, textvariable=self.search_var,
                                 relief="flat", bd=0, bg=UI_SOFT, fg=UI_TEXT,
                                 insertbackground=UI_TEXT, font=("Segoe UI", 11))
        search_entry.pack(side="left", padx=(10, 4), pady=8)
        search_entry.bind("<Return>", lambda e: self._on_search())
        search_entry.bind("<FocusIn>", self._on_search_focus_in)
        search_entry.bind("<Down>", self._on_search_nav)
        search_entry.bind("<Up>", self._on_search_nav)
        search_entry.bind("<Escape>", lambda e: self._close_search_dropdown())
        self.search_entry = search_entry
        self._search_wrap = search_wrap
        self._search_dropdown = None
        self._search_type_job = None
        self.search_var.trace_add("write", self._on_search_type)

        search_btn = tk.Button(search_wrap, text="🔍", command=self._on_search,
                                font=("Segoe UI Emoji", 10), bg=UI_SOFT, activebackground=UI_SOFT,
                                fg=UI_TEXT_MUTED, activeforeground=UI_TEXT_MUTED,
                                relief="flat", bd=0, cursor="hand2", padx=8)
        search_btn.pack(side="left", padx=(0, 6))
        self.search_btn = search_btn

        def _search_tooltip_text():
            if self._indexing:
                return ("Your osu! songs folder is currently being indexed. "
                         "Search will become available once indexing is complete.")
            if self._needs_manual_index_start():
                return "Search requires indexing your osu! Songs folder. Click \u201cStart Indexing\u201d to begin."
            return "Search"

        _add_tooltip(search_btn, _search_tooltip_text)
        _add_tooltip(search_entry, _search_tooltip_text)

        # Indexing status: a compact label, swapped for "Index Complete!"
        # text once a build finishes, plus a self-contained two-row group
        # (text + cancel button on top, determinate progress bar beneath)
        # shown only while a build is actually running. Both live in this
        # same corner of the title bar, matching where the old
        # indeterminate-spinner version used to sit (an earlier version
        # tried a full-width banner across the whole window instead;
        # reverted as excessive for what's a routine background refresh).
        # The progress group is packed/unpacked as one unit — same as
        # index_full_button/start_indexing_button below — so mixing its
        # internal side="top" rows with this frame's own side="left"
        # children never has to happen at the same packing level.
        from ui.widgets import _IndexProgressBar
        self.index_status_frame = tk.Frame(bar, bg=UI_BG)
        self.index_status_var = tk.StringVar(value="")
        self.index_status_label = tk.Label(self.index_status_frame, textvariable=self.index_status_var,
                                            bg=UI_BG, fg=UI_TEXT_MUTED, font=("Segoe UI", 10))
        self.index_status_label.pack(side="left")

        self._index_progress_group = tk.Frame(self.index_status_frame, bg=UI_BG)
        progress_top_row = tk.Frame(self._index_progress_group, bg=UI_BG)
        progress_top_row.pack(side="top", fill="x")
        tk.Label(progress_top_row, text="Index in progress", bg=UI_BG, fg=UI_TEXT_MUTED,
                 font=("Segoe UI", 10)).pack(side="left")
        self._index_cancel_btn = self._make_icon_button(
            progress_top_row, "✕", self._cancel_indexing, font=("Segoe UI", 9))
        self._index_cancel_btn.pack(side="right")
        _add_tooltip(self._index_cancel_btn, "Cancel indexing", align="right")
        self.index_progress_bar = _IndexProgressBar(self._index_progress_group, bg=UI_BG, width=140)
        self.index_progress_bar.pack(side="top", fill="x", pady=(2, 0))

        self.index_full_button = self._make_accent_button(
            self.index_status_frame, "Index Full Library",
            lambda: self.build_song_index(full=True))
        _add_tooltip(self.index_full_button,
                     "100 most recently imported osu!taiko maps have been "
                     "indexed for search.\nClick this button to fully index "
                     "your entire osu! song folder.", align="right")

        self.start_indexing_button = self._make_accent_button(
            self.index_status_frame, "▶  Start Indexing", self._on_start_indexing_clicked)
        _add_tooltip(self.start_indexing_button,
                     "Click this button to index the 100 most recently "
                     "imported taiko maps", align="right")

        folder_btn = self._make_icon_button(bar, "📁", self.browse_for_map_folder)
        folder_btn.pack(side="left", padx=(0, 6), pady=13)
        _add_tooltip(folder_btn, "Open map manually", align="center")

        lightning_btn = self._make_icon_button(bar, "📡", self.pickup_current_map)
        lightning_btn.pack(side="left", padx=(0, 6), pady=13)
        _add_tooltip(lightning_btn, "Open map from osu!", align="center")

        # No textvariable here (unlike most labels in this app) — the
        # displayed text is a *truncated* view of now_selecting_var's real
        # value (see _update_now_selecting_wraplength, which now truncates
        # with an ellipsis instead of wrapping), so this label's own text
        # is set explicitly from that logic rather than mirroring the
        # StringVar directly.
        title_font = ("Segoe UI", 11)
        title_lbl = tk.Label(bar, anchor="w",
                              justify="left", bg=UI_SOFT, fg=UI_TEXT, font=title_font,
                              padx=16, pady=10, highlightthickness=1,
                              highlightbackground=UI_BORDER, highlightcolor=UI_BORDER)
        title_lbl.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=13)
        self._now_selecting_font = tkfont.Font(font=title_font)
        self.now_selecting_var.trace_add("write", self._update_now_selecting_wraplength)
        self._titlebar = bar
        self._now_selecting_label = title_lbl

        romanise_btn = self._make_icon_button(bar, "あ", self.toggle_metadata_display,
                                               font=("Segoe UI", 11))
        romanise_btn.pack(side="left", padx=(0, 6), pady=13)
        _add_tooltip(romanise_btn, "Romanisation Toggle", align="center")

        open_folder_btn = self._make_icon_button(bar, "📂", self.open_current_map_folder)
        open_folder_btn.pack(side="left", padx=(0, 6), pady=13)
        _add_tooltip(open_folder_btn, "Open currently selected song folder", align="center")

        beatmap_link_btn = self._make_icon_button(bar, "🔗", self.open_beatmap_page)
        beatmap_link_btn.pack(side="left", padx=(0, 6), pady=13)
        _add_tooltip(beatmap_link_btn, "Open beatmap page", align="center")

        settings_btn = self._make_icon_button(bar, "⚙", self.open_settings)
        settings_btn.pack(side="left", padx=(0, 14), pady=13)
        _add_tooltip(settings_btn, "Settings", align="center")

        # No custom minimize/maximize/close buttons — the OS window chrome
        # already provides these; duplicating them here was redundant.

        tk.Frame(self, bg=UI_BORDER, height=1).pack(side="top", fill="x")

        # Keeps the "Now Selecting" label from pushing every button to its
        # right out of the visible window once a map's title is long — the
        # window already has an explicit .geometry() set (see __init__),
        # so it won't auto-grow to fit an over-wide label the way an
        # un-sized Tk window would; the label would just overflow off the
        # right edge instead, taking the romanise/folder/link/settings
        # buttons with it. bar's own <Configure> catches a window resize;
        # index_status_frame's catches its own width changing as the
        # indexing progress bar/buttons inside it come and go (that alone
        # doesn't change bar's outer size, so bar's own Configure wouldn't
        # otherwise fire for it).
        bar.bind("<Configure>", self._update_now_selecting_wraplength)
        self.index_status_frame.bind("<Configure>", self._update_now_selecting_wraplength)
        self._update_now_selecting_wraplength()

    def _update_now_selecting_wraplength(self, *_args):
        """Recomputes and applies the "Now Selecting" label's displayed
        text so it's truncated with an ellipsis instead of wrapping onto
        extra lines when it demands more width than is actually left over
        in the title bar — wrapping made the whole title bar grow taller
        (and every button in it shift down) whenever a long map title was
        selected. Deferred via after_idle rather than applied synchronously
        from the <Configure> handler that triggers it — setting this
        directly inside a Configure callback firing as *part of* the very
        pack computation it's reacting to corrupted the layout of every
        widget packed after the label (confirmed empirically: they
        collapsed to 0-1px wide). Also fires on now_selecting_var's own
        trace (a new map/diff selected) since the *text* to fit changed,
        not just the available width — the old wraplength-only version
        never needed this, since a StringVar-bound label re-wraps its new
        text automatically, but a manually truncated one doesn't."""
        def _apply():
            self._now_selecting_layout_job = None
            if not self.winfo_exists():
                return
            siblings = [w for w in self._titlebar.winfo_children()
                        if w is not self._now_selecting_label and w.winfo_ismapped()]
            # winfo_reqwidth() doesn't include each sibling's own padx from
            # its pack() call — a flat per-widget allowance covers that
            # (and the label's own internal padding) without having to
            # track each one's actual padx individually.
            reserved = sum(w.winfo_reqwidth() for w in siblings) + 12 * len(siblings) + 20
            available = max(150, self._titlebar.winfo_width() - reserved)
            full_text = self.now_selecting_var.get()
            self._now_selecting_label.configure(
                text=_truncate_to_width(full_text, self._now_selecting_font, available))
        if getattr(self, "_now_selecting_layout_job", None) is None:
            self._now_selecting_layout_job = self.after_idle(_apply)
