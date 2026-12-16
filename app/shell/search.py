"""Search components for the application shell."""

from .constants import (
    APP_TITLE,
    SIDEBAR_ITEMS,
)


class SearchMixin:
    def _search_tools(self, query):
        query = query.strip().lower()
        for item in SIDEBAR_ITEMS:
            if query and query in item.lower():
                self.show_frame(item)
                return True
        return False

    def _on_search_focus_in(self, _event=None):
        if self.search_var.get() == "Search osu! map...":
            self.search_var.set("")

    def _on_search(self):
        query = self.search_var.get().strip()
        if not query or query == "Search osu! map...":
            return
        # A tool name takes priority (cheap, instant); otherwise treat it as
        # a song search over the indexed Songs folder.
        if self._search_tools(query):
            self._close_search_dropdown()
            return
        dd = getattr(self, "_search_dropdown", None)
        if dd is not None and dd.winfo_exists():
            folder = dd.activate()
            if folder:
                self._on_search_pick(folder)
                return
        self.search_songs(query)

    # -- live search-as-you-type dropdown ---------------------------------
    def _on_search_type(self, *_):
        """Debounced trace on search_var — refreshes the results dropdown
        ~140ms after the last keystroke."""
        if self._search_type_job:
            try:
                self.after_cancel(self._search_type_job)
            except Exception:
                pass
        self._search_type_job = self.after(140, self._update_search_dropdown)

    def _update_search_dropdown(self):
        # Cancel any still-pending debounced job — this method is also
        # called directly (keyboard nav, the 🔍 button), and a stale
        # trailing job firing afterward would reopen a just-closed dropdown.
        if self._search_type_job:
            try:
                self.after_cancel(self._search_type_job)
            except Exception:
                pass
            self._search_type_job = None
        raw = self.search_var.get().strip()
        if not raw or raw == "Search osu! map...":
            self._close_search_dropdown()
            return
        if self._indexing or not self.song_index:
            # Nothing to search yet — the 🔍 button still gives the
            # helpful "index first" alerts via search_songs().
            self._close_search_dropdown()
            return
        q = raw.lower()
        matches = [e for e in self.song_index if q in e["blob"]][:25]
        self._show_search_dropdown(matches)

    def _show_search_dropdown(self, matches):
        dd = getattr(self, "_search_dropdown", None)
        if dd is None or not dd.winfo_exists():
            from ui.search import SongSearchDropdown
            dd = SongSearchDropdown(self, self._search_wrap, self._on_search_pick)
            self._search_dropdown = dd
        dd.set_results(matches, romanised=self.use_romanised_display)
        dd.present()

    def _close_search_dropdown(self, *_):
        if self._search_type_job:
            try:
                self.after_cancel(self._search_type_job)
            except Exception:
                pass
            self._search_type_job = None
        dd = getattr(self, "_search_dropdown", None)
        if dd is not None and dd.winfo_exists():
            dd.destroy()
        self._search_dropdown = None

    def _on_search_pick(self, folder):
        self._close_search_dropdown()
        self._select_map_folder(folder)

    def _on_search_nav(self, event):
        dd = getattr(self, "_search_dropdown", None)
        if dd is None or not dd.winfo_exists():
            if event.keysym == "Down":
                self._update_search_dropdown()
            return "break"
        dd.move_active(1 if event.keysym == "Down" else -1)
        return "break"

    def _search_dd_global_click(self, event):
        dd = getattr(self, "_search_dropdown", None)
        if dd is None or not dd.winfo_exists():
            return
        try:
            ws = str(event.widget)
            if ws.startswith(str(dd)) or ws.startswith(str(self._search_wrap)):
                return
        except Exception:
            pass
        self._close_search_dropdown()

    def _reposition_search_dropdown(self, _event=None):
        dd = getattr(self, "_search_dropdown", None)
        if dd is not None and dd.winfo_exists():
            dd.reposition()

    def search_songs(self, query, _retries=0):
        from ui.dialogs import _show_alert

        if self._indexing:
            if _retries > 100:  # ~20s safety cap
                _show_alert(self, APP_TITLE, "Still indexing — try searching again in a moment.")
                return
            self.after(200, lambda: self.search_songs(query, _retries + 1))
            return
        if not self.song_index:
            if not self.osu_songs_folder:
                _show_alert(self, APP_TITLE, "Set your osu! Songs folder first (⚙ Settings).")
                return
            if self._indexed_once:
                _show_alert(self, APP_TITLE, "No beatmaps found in your Songs folder.")
                return
            if self._needs_manual_index_start():
                # Manual mode never auto-indexes, and a cancelled
                # Partial/Full-mode attempt is treated the same way here —
                # silently restarting the very build the user just
                # cancelled would make Cancel feel like it didn't work.
                _show_alert(self,
                    APP_TITLE,
                    "Song Index on Startup is set to Manual Index — click "
                    "Start Indexing (next to the search box) first.",
                )
                return
            self.build_song_index()
            self.after(200, lambda: self.search_songs(query, _retries + 1))
            return

        q = query.strip().lower()
        matches = [entry for entry in self.song_index if q in entry["blob"]]
        if not matches:
            _show_alert(self, APP_TITLE, f'No songs matched "{query}".')
            return
        self._show_search_dropdown(matches[:25])
