"""Indexing components for the application shell."""

import os
import threading
import osu_parser
from .config import (
    load_song_index_cache,
    save_song_index_cache,
)


class IndexingMixin:
    def _check_previously_indexed_full(self) -> bool:
        """Whether a full-library index of the *current* Songs folder was
        already completed and persisted in an earlier session (see
        save_song_index_cache, written at the end of a successful
        build_song_index(full=True) run). Used by _start_indexing_per_mode
        so Partial Index mode doesn't keep offering "Index Full Library"
        every single launch once that's already been done — the per-folder
        mtime cache makes redoing the full scan cheap anyway."""
        cache = load_song_index_cache()
        return bool(cache.get("indexed_full")) and cache.get("songs_folder") == self.osu_songs_folder

    def _start_indexing_per_mode(self):
        """Kicks off indexing the way "Song Index on Startup" (in Settings)
        says to — used both at app launch and whenever the Songs folder
        actually changes."""
        if self.song_index_mode == "manual":
            return  # the user has to click the Start Indexing button
        elif self.song_index_mode == "full" or self._previously_indexed_full:
            self.build_song_index(full=True)
        else:  # "partial" (default), never fully indexed before
            self.build_song_index()

    def _needs_manual_index_start(self):
        """True whenever nothing is indexed yet and it's not going to fix
        itself on its own — either Manual Index mode was picked (which
        never auto-indexes) or the last index attempt was explicitly
        cancelled partway through. A cancelled Partial/Full-mode index is
        deliberately treated the same as Manual mode from this point on:
        letting search_songs() quietly restart the very build the user
        just cancelled would make Cancel feel like it didn't do anything.
        Cleared the moment a new index build actually starts (see
        build_song_index) or once one finishes (self._indexed_once)."""
        return (self.song_index_mode == "manual" or self._index_was_cancelled) and not self._indexed_once

    def _refresh_manual_index_button(self):
        """Shows the "Start Indexing" button in the same spot the progress
        bar/"Index Full Library" button normally live, whenever nothing's
        indexed yet and nothing is going to index it automatically (see
        _needs_manual_index_start) — once indexing has happened once, this
        button's job is done and the usual "Index Full Library" button
        (for a full re-index) takes over that spot instead."""
        if self._needs_manual_index_start() and not self._indexing:
            if not self.index_status_frame.winfo_ismapped():
                self.index_status_frame.pack(side="left", padx=(4, 0))
            self.start_indexing_button.pack(side="left")
        else:
            self.start_indexing_button.pack_forget()
        self._sync_search_availability()

    def _sync_search_availability(self):
        """Search only makes sense once there's something to search — grays
        out the search box and its magnifying-glass button (with an
        explanatory tooltip) while actively indexing, or whenever nothing's
        indexed yet and nothing will index it automatically (see
        _needs_manual_index_start)."""
        if self._indexing:
            state = "disabled"
        elif self._needs_manual_index_start():
            state = "disabled"
        else:
            state = "normal"
        self.search_entry.configure(state=state)
        self.search_btn.configure(state=state)

    def _on_start_indexing_clicked(self):
        self.start_indexing_button.pack_forget()
        self.build_song_index()

    def _show_indexing_status(self):
        """Shows the compact indexing-progress group — "Index in progress"
        + a cancel button on one row, a determinate progress bar on the
        row beneath it — inline in the title bar's index_status_frame
        corner, the same spot the old indeterminate-spinner version used
        to occupy (a full-width banner across the whole window was tried
        first and reverted as excessive for what's a routine background
        refresh)."""
        self.index_progress_bar.set_progress(0.0)
        self._index_cancel_btn.configure(state="normal")
        self.index_full_button.pack_forget()
        self.start_indexing_button.pack_forget()
        self.index_status_var.set("")
        if not self.index_status_frame.winfo_ismapped():
            self.index_status_frame.pack(side="left", padx=(4, 0))
        self._index_progress_group.pack(side="left")
        self._sync_search_availability()

    def _hide_indexing_status(self):
        self._index_progress_group.pack_forget()

    def _cancel_indexing(self):
        """Just flips the shared cancel flag — the indexing worker thread
        checks it once per folder scanned (cheap, so response is near-
        instant) and posts `_on_index_cancelled` back to the main thread
        itself once it actually notices, rather than tearing anything down
        here directly (the thread is still running and touching
        self.song_index-adjacent locals at this point)."""
        self._index_cancel_btn.configure(state="disabled")
        if self._index_cancel_event is not None:
            self._index_cancel_event.set()

    # ------------------------------------------------------------------
    # Song search
    # ------------------------------------------------------------------
    def build_song_index(self, full: bool = False, limit: int = 100):
        """Builds a lightweight searchable index (artist/title/tags/mapper/
        background per beatmap set) in a background thread so the UI never
        freezes, even for large Songs folders. By default only indexes the
        `limit` most recently modified mapsets (a reasonable proxy for
        "latest downloaded") — call with full=True to index everything.
        Per-folder scan results are cached to disk (SONG_INDEX_CACHE_PATH,
        see load/save_song_index_cache) across runs, keyed by mapset folder
        mtime — an unchanged folder is skipped entirely on the next scan
        (whether that scan is Partial or Full; both draw from the same
        cache), a new/modified folder is (re)scanned, and a folder that's
        been deleted since the last scan is dropped from the cache. Only
        the per-folder taiko/metadata check is cached — which entries
        actually end up in the visible index (top `limit` vs. everything)
        is still recomputed fresh every call.
        Cancellable via the compact indicator's ✕ button (see
        _cancel_indexing) — both loops below check the shared cancel event
        every iteration, cheap enough that response feels immediate even
        though nothing here can forcibly interrupt whichever single file
        read is in flight at the moment Cancel is clicked."""
        if self._indexing or not self.osu_songs_folder or not os.path.isdir(self.osu_songs_folder):
            return
        self._indexing = True
        self._index_was_cancelled = False
        cancel_event = threading.Event()
        self._index_cancel_event = cancel_event
        self._refresh_manual_index_button()
        self._show_indexing_status()

        def work():
            index = []
            try:
                names = os.listdir(self.osu_songs_folder)
                listdir_ok = True
            except OSError:
                names = []
                listdir_ok = False

            # Reuse whatever was cached from the last run — but only if it
            # was built against this same Songs folder; a cache from a
            # different folder is meaningless here and just left to be
            # naturally overwritten below. Keyed by mapset folder *name* to
            # {"mtime", "meta", "diff_names"}: as long as a folder's own
            # mtime hasn't changed since it was last scanned, its (possibly
            # expensive, multi-file) taiko/metadata check can be skipped
            # entirely — `meta=None` is cached too, so a non-taiko mapset
            # isn't re-scanned on every launch either. A cache written
            # before "diff_names" existed is missing that key, so it's
            # treated as stale below and re-scanned once rather than
            # silently searching without diff names forever.
            cache = load_song_index_cache()
            same_folder = cache["songs_folder"] == self.osu_songs_folder
            cache_entries = cache["entries"] if same_folder else {}
            # Preserve a previously-completed full index's flag across a
            # partial scan (which re-saves this same file below to persist
            # its own folder-mtime progress) — only a successful full scan
            # (see the "if full:" block further down) is allowed to set this
            # True, but a partial scan must not silently clear it back to
            # False just by saving the cache again.
            previously_indexed_full = same_folder and cache.get("indexed_full", False)

            total = len(names)
            # Capped so a huge Songs folder doesn't flood the Tk event
            # queue with one self.after() per folder — ~200 progress-bar
            # updates over the whole scan is plenty smooth.
            update_every = max(1, total // 200)

            # Determine which folders are taiko mapsets *before* limiting to
            # the most recent N — otherwise a library with lots of non-taiko
            # sets could yield far fewer than `limit` taiko entries. Checking
            # each diff's [General] Mode field is cheap (the reader stops
            # well before parsing notes/timing points), so doing this for
            # every folder up front is still fast overall — and with the
            # cache above, only ever actually happens for a folder that's
            # new or has changed since the last scan.
            taiko_entries = []  # (mtime, name, folder, meta, diff_names)
            seen_names = set()
            for i, name in enumerate(names):
                if cancel_event.is_set():
                    self.after(0, self._on_index_cancelled)
                    return
                if total and (i % update_every == 0 or i == total - 1):
                    frac = (i + 1) / total
                    self.after(0, lambda f=frac: self.index_progress_bar.set_progress(f))
                folder = os.path.join(self.osu_songs_folder, name)
                if not os.path.isdir(folder):
                    continue
                seen_names.add(name)
                try:
                    mtime = os.path.getmtime(folder)
                except OSError:
                    mtime = 0

                cached = cache_entries.get(name)
                if cached is not None and cached.get("mtime") == mtime and "diff_names" in cached:
                    meta = cached.get("meta")
                    diff_names = cached.get("diff_names") or []
                else:
                    # Collect every taiko diff's own [Version] name (not
                    # just the first one) so a difficulty like "Ura Oni" or
                    # a custom name is searchable even when it doesn't
                    # appear anywhere in the set's artist/title/tags —
                    # `meta` itself still comes from whichever taiko diff
                    # is found first, matching the previous behaviour.
                    osu_files = osu_parser.list_difficulty_files(folder)
                    meta = None
                    diff_names = []
                    for osu_file in osu_files:
                        candidate_meta = osu_parser.read_basic_metadata(os.path.join(folder, osu_file))
                        if candidate_meta and candidate_meta.get("Mode") == "1":
                            if meta is None:
                                meta = candidate_meta
                            version = (candidate_meta.get("Version") or "").strip()
                            if version:
                                diff_names.append(version)
                    cache_entries[name] = {"mtime": mtime, "meta": meta, "diff_names": diff_names}

                if not meta:
                    continue
                taiko_entries.append((mtime, name, folder, meta, diff_names))

            if listdir_ok:
                # Drop cache entries for mapsets that no longer exist (e.g.
                # an old indexed map that was deleted) so the cache file
                # doesn't grow stale entries forever.
                cache_entries = {k: v for k, v in cache_entries.items() if k in seen_names}
                save_song_index_cache(self.osu_songs_folder, cache_entries,
                                       indexed_full=previously_indexed_full)

            if full:
                taiko_entries.sort(key=lambda e: e[1])  # alphabetical when doing everything
            else:
                taiko_entries.sort(key=lambda e: e[0], reverse=True)  # most recently modified first
                taiko_entries = taiko_entries[:limit]

            for _mtime, name, folder, meta, diff_names in taiko_entries:
                if cancel_event.is_set():
                    self.after(0, self._on_index_cancelled)
                    return
                artist, title = meta["Artist"], meta["Title"]
                romanised_artist = meta.get("RomanisedArtist", "") or artist
                romanised_title = meta.get("RomanisedTitle", "") or title
                display = f"{artist} - {title}".strip(" -") or name
                display_romanised = f"{romanised_artist} - {romanised_title}".strip(" -") or name
                # Generic diff names ("Oni", "Muzukashii", ...) are filtered
                # out here rather than at collection time, so the cached
                # diff_names list stays the full, unfiltered set of names —
                # this filtering step then applies correctly regardless of
                # whether diff_names came from a fresh scan or an
                # already-cached entry, with no cache schema bump needed.
                custom_diff_names = [n for n in diff_names if not osu_parser.is_generic_taiko_diff_name(n)]
                blob = " ".join([
                    artist, title, romanised_artist, romanised_title,
                    meta.get("Mapper", ""), meta.get("Tags", ""), name,
                    " ".join(custom_diff_names),
                ]).lower()
                bg_path = None
                if meta.get("BackgroundFile"):
                    candidate = os.path.join(folder, meta["BackgroundFile"])
                    if os.path.exists(candidate):
                        bg_path = candidate
                index.append({
                    "folder": folder, "display": display, "display_romanised": display_romanised,
                    "blob": blob, "bg_path": bg_path,
                })
            self.song_index = index
            self._indexing = False
            self._indexed_once = True
            if full:
                self._indexed_full = True
                self._previously_indexed_full = True
                # Persist the "this folder has been fully indexed" flag so a
                # future launch (Partial Index mode included, see
                # _check_previously_indexed_full) knows not to offer "Index
                # Full Library" again for no reason — the per-folder mtime
                # cache already makes redoing this scan cheap either way.
                save_song_index_cache(self.osu_songs_folder, cache_entries, indexed_full=True)
            self.after(0, self._on_index_complete)

        threading.Thread(target=work, daemon=True).start()

    def _on_index_complete(self):
        self._index_cancel_event = None
        self._hide_indexing_status()
        self.index_status_var.set("Index Complete!")
        if not self.index_status_frame.winfo_ismapped():
            self.index_status_frame.pack(side="left", padx=(4, 0))
        self._refresh_manual_index_button()
        # Clear the status a couple seconds later so it doesn't linger
        # forever, but only if another index build hasn't started since.
        self.after(2500, self._clear_index_status_if_idle)

    def _on_index_cancelled(self):
        self._indexing = False
        self._index_cancel_event = None
        # Marks this the same as "Manual Index, nothing indexed yet" from
        # here on (see _needs_manual_index_start) — otherwise a
        # Partial/Full-mode cancel would leave search silently re-
        # triggering the very build that was just cancelled the next time
        # it's used, which would make Cancel look like it did nothing.
        self._index_was_cancelled = True
        self._hide_indexing_status()
        self.index_status_var.set("")
        self._refresh_manual_index_button()
        from ui.notifications import show_toast
        show_toast(self, "Indexing cancelled", bg="#d32f2f", fg="#ffffff")

    def _clear_index_status_if_idle(self):
        if self._indexing:
            return
        self.index_status_var.set("")
        if self._indexed_once and not self._indexed_full:
            # A full re-index is still worth offering — show the button
            # right where the status text was.
            self.index_full_button.pack(side="left")
        else:
            self.index_status_frame.pack_forget()
