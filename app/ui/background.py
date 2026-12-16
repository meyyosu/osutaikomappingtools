"""Background UI components."""

import os
import tkinter as tk
from tkinter import filedialog
import osu_parser
import tools_logic as logic
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _ask_choice_dialog,
    _ask_waifu2x_required_choice,
    _confirm_partial_diff_apply,
    _show_alert,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    LightDropdown,
    LightSpinner,
    RoundedCard,
    _make_accent_button,
    _make_ghost_button,
    _position_over_window,
    _style_light_body,
)


# =============================================================================
class BgOffsetShifterFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Background Settings", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row,
                                "Preview and set BG offset without having to manually "
                                "repeatedly type and guess the desired number.")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        bg_row = tk.Frame(self.body, bg=FRONT_BG)
        bg_row.pack(fill="x", padx=24, pady=(4, 16))
        tk.Label(bg_row, text="BG File:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.bg_var = tk.StringVar()
        self.bg_combo = LightDropdown(bg_row, self.bg_var, width=30, page_bg=FRONT_BG)
        self.bg_combo.pack(side="left", padx=(10, 0))
        self.bg_combo.bind("<<ComboboxSelected>>", self._on_bg_selected)
        _make_ghost_button(bg_row, "Browse...", self.browse_bg).pack(side="left", padx=(10, 0))

        self.card = RoundedCard(self.body, flat=True)
        self.card.pack(fill="x", padx=24, pady=(0, 16))
        body = self.card.body

        row2 = tk.Frame(body, bg=FRONT_BG)
        row2.pack(fill="x", pady=(0, 12))
        tk.Label(row2, text="New Offset:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.offset_var = tk.StringVar(value="0")
        LightSpinner(row2, self.offset_var, from_=-10_000, to=10_000, increment=1,
                     width=8, fmt="%d", bg=FRONT_BG).pack(side="left", padx=(10, 10))
        _make_ghost_button(row2, "Preview", self.open_preview).pack(side="left")

        self.convert_jpg_var = tk.BooleanVar(value=False)
        LightCheckbox(body, "Convert to .jpg", self.convert_jpg_var, bg=FRONT_BG).pack(anchor="w", pady=(0, 12))

        upscale_row = tk.Frame(body, bg=FRONT_BG)
        upscale_row.pack(fill="x", pady=(0, 8))
        self.upscale_bg_var = tk.BooleanVar(value=False)
        LightCheckbox(upscale_row, "Upscale BG", self.upscale_bg_var,
                      command=self._on_upscale_toggled, bg=FRONT_BG).pack(side="left")
        _upscale_info = InfoIcon(upscale_row, "Upscale the BG using waifu2x")
        _upscale_info.configure(bg=FRONT_BG)
        _upscale_info.pack(side="left", padx=(4, 0))
        self.upscale_config_btn = _make_ghost_button(upscale_row, "Configure",
                                                      self.open_upscale_config)
        self.upscale_config_btn.pack(side="left", padx=(10, 0))

        downscale_row = tk.Frame(body, bg=FRONT_BG)
        downscale_row.pack(fill="x", pady=(0, 12))
        self.downscale_bg_var = tk.BooleanVar(value=False)
        LightCheckbox(downscale_row, "Downscale BG", self.downscale_bg_var,
                      command=self._on_downscale_toggled, bg=FRONT_BG).pack(side="left")
        _downscale_info = InfoIcon(
            downscale_row,
            "Make the oversized BG image fit RC dimension",
        )
        _downscale_info.configure(bg=FRONT_BG)
        _downscale_info.pack(side="left", padx=(4, 0))
        self._sync_upscale_state()

        self.diff_list = DiffCheckList(body, app, light=True)
        self.diff_list.pack(fill="both", expand=True, pady=(0, 16))

        btn_row = tk.Frame(body, bg=FRONT_BG)
        btn_row.pack(fill="x")
        _make_accent_button(btn_row, "Apply", self.apply).pack(side="right")

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self.refresh()

    def refresh(self):
        folder, diffs = self.app.get_diff_files()
        images = logic.list_song_folder_images(folder) if folder else []
        current_bg = None
        image_names = {os.path.normcase(os.path.normpath(name)): name for name in images}
        if folder and diffs:
            # Follow the difficulty the app actually selected (especially
            # live osu! auto-pickup), rather than an unrelated alphabetic
            # first file which may use a different background.
            preferred = getattr(self.app, "current_diff_filename", None)
            candidates = ([preferred] if preferred in diffs else []) + [
                name for name in diffs if name != preferred
            ]
            for filename in candidates:
                try:
                    bm = osu_parser.Beatmap(os.path.join(folder, filename))
                except OSError:
                    continue
                referenced = bm.get_background_filename()
                if not referenced:
                    continue
                key = os.path.normcase(os.path.normpath(referenced))
                detected = image_names.get(key)
                if detected:
                    current_bg = detected
                    break
                # A valid .osu event may reference an image in a subfolder;
                # include that exact relative path without flooding the
                # dropdown with unrelated storyboard assets.
                candidate = os.path.abspath(os.path.join(folder, referenced))
                try:
                    inside_folder = os.path.commonpath((os.path.abspath(folder), candidate)) == os.path.abspath(folder)
                except ValueError:
                    inside_folder = False
                if (inside_folder and os.path.isfile(candidate)
                        and referenced.lower().endswith((".jpg", ".jpeg", ".png"))):
                    images.append(referenced)
                    image_names[key] = referenced
                    current_bg = referenced
                    break
        self.bg_combo.set_values(sorted(images, key=str.casefold))
        if current_bg:
            self.bg_var.set(current_bg)
        elif images:
            self.bg_var.set(images[0])
        else:
            self.bg_var.set("")
        self._refresh_diff_selection(folder, diffs)
        # See OffsetShifterFrame.refresh for why this outer card needs an
        # explicit redraw after the nested diff checklist's own height
        # changes — the diff_list's own card only resyncs itself.
        self.card.redraw()
        self._prefill_current_offset()

    def _on_bg_selected(self, _event=None):
        folder, diffs = self.app.get_diff_files()
        self._refresh_diff_selection(folder, diffs)
        self._prefill_current_offset()

    def _refresh_diff_selection(self, folder, diffs):
        """Tick diffs already using the selected BG.

        A file used by no difficulty is treated as an external/new BG and
        keeps the traditional all-diffs selection.
        """
        selected_bg = os.path.normcase(self.bg_var.get().strip())
        matching = []
        if folder and selected_bg:
            for filename in diffs:
                try:
                    bm = osu_parser.Beatmap(os.path.join(folder, filename))
                except OSError:
                    continue
                attached_bg = bm.get_background_filename()
                if attached_bg and os.path.normcase(attached_bg) == selected_bg:
                    matching.append(filename)
        self.diff_list.refresh(preselect_files=matching or None)
        self.card.redraw()

    def browse_bg(self):
        folder, _ = self.app.get_diff_files()
        if not folder:
            _show_alert(self, "No map loaded", "Load a map before browsing for a background image.")
            return
        path = filedialog.askopenfilename(
            title="Select background image",
            filetypes=[("Image files", "*.jpg *.jpeg *.png"), ("All files", "*.*")],
        )
        if not path:
            return
        final_name = logic.import_external_bg_image(folder, path)
        self.refresh()
        self.bg_var.set(final_name)
        self._refresh_diff_selection(folder, self.app.get_diff_files()[1])
        self._prefill_current_offset()

    def _prefill_current_offset(self):
        """Load the selected background's saved y offset.

        Different backgrounds in one set can have different offsets, so
        read from the first difficulty actually attached to this image.
        A new/external image has no saved offset yet and starts at zero.
        """
        folder, diffs = self.app.get_diff_files()
        selected_bg = os.path.normcase(self.bg_var.get().strip())
        if folder and selected_bg:
            for filename in diffs:
                try:
                    bm = osu_parser.Beatmap(os.path.join(folder, filename))
                except OSError:
                    continue
                attached_bg = bm.get_background_filename()
                if attached_bg and os.path.normcase(attached_bg) == selected_bg:
                    _, y = bm.get_background_offset()
                    self.offset_var.set(str(y))
                    return
        self.offset_var.set("0")

    def open_preview(self):
        existing = getattr(self, "_preview_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        folder, _ = self.app.get_diff_files()
        if not folder or not self.bg_var.get():
            _show_alert(self, "No background", "Pick a background image first.")
            return
        try:
            offset = int(float(self.offset_var.get()))
        except ValueError:
            offset = 0
        self._preview_win = PreviewWindow(self, folder, self.bg_var.get(), offset, self._set_offset)

    def _set_offset(self, value):
        self.offset_var.set(str(value))

    def _sync_upscale_state(self):
        state = "normal" if self.upscale_bg_var.get() else "disabled"
        self.upscale_config_btn.configure(state=state)

    def _on_upscale_toggled(self):
        if self.upscale_bg_var.get():
            self.downscale_bg_var.set(False)
        self._sync_upscale_state()

    def _on_downscale_toggled(self):
        if self.downscale_bg_var.get():
            self.upscale_bg_var.set(False)
        self._sync_upscale_state()

    def open_upscale_config(self):
        existing = getattr(self, "_upscale_cfg_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        self._upscale_cfg_win = Waifu2xConfigWindow(self, self.app)

    def _choose_bg_output(self, folder, source, output):
        """Resolve a conversion collision before any image is changed."""
        if (os.path.normcase(os.path.abspath(os.path.join(folder, source))) ==
                os.path.normcase(os.path.abspath(os.path.join(folder, output)))
                or not os.path.exists(os.path.join(folder, output))):
            return output, False
        base, ext = os.path.splitext(output)
        alternate = base + "_alt" + ext
        number = 2
        while os.path.exists(os.path.join(folder, alternate)):
            alternate = f"{base}_alt{number}{ext}"
            number += 1
        choice = _ask_choice_dialog(
            self, "Background file already exists",
            f'"{output}" already exists in this map folder. '
            "Rename the converted background or overwrite the existing image?",
            [(f"Rename to {alternate}", "rename"),
             (f"Overwrite {output}", "overwrite"), ("Go back", "cancel")])
        if choice == "cancel":
            return None
        return (alternate, False) if choice == "rename" else (output, True)

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        bg = self.bg_var.get()
        if not bg:
            _show_alert(self, "No background", "Pick a background image.")
            return
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        try:
            offset = int(float(self.offset_var.get()))
        except ValueError:
            _show_alert(self, "Invalid value", "Offset must be a number.")
            return
        convert_jpg = self.convert_jpg_var.get()
        upscale_cfg = dict(self.app.waifu2x_config) if self.upscale_bg_var.get() else None
        upscale_output, overwrite_upscale = None, False
        jpg_filename, overwrite_jpg = None, False
        try:
            if convert_jpg and bg.lower().endswith(".png"):
                # Only warn about unchecked diffs that actually use this PNG.
                source = os.path.normcase(os.path.abspath(os.path.join(folder, bg)))
                unchecked = []
                for label, var in self.diff_list.vars.items():
                    if var.get():
                        continue
                    bm = osu_parser.Beatmap(os.path.join(folder, self.diff_list.label_to_file[label]))
                    referenced = bm.get_background_filename()
                    if referenced and os.path.normcase(os.path.abspath(os.path.join(folder, referenced))) == source:
                        unchecked.append(label)
                if not _confirm_partial_diff_apply(self, self.diff_list, "background", unchecked):
                    return

            conversion_source = bg
            if upscale_cfg is not None:
                ext = ".png" if str(upscale_cfg.get("format")).lower() == "png" else ".jpg"
                choice = self._choose_bg_output(folder, bg, os.path.splitext(bg)[0] + ext)
                if choice is None:
                    return
                upscale_output, overwrite_upscale = choice
                conversion_source = upscale_output
            if convert_jpg and conversion_source.lower().endswith(".png"):
                choice = self._choose_bg_output(
                    folder, conversion_source, os.path.splitext(conversion_source)[0] + ".jpg")
                if choice is None:
                    return
                jpg_filename, overwrite_jpg = choice
        except Exception as e:
            _show_alert(self, "Error", str(e))
            return

        if self.upscale_bg_var.get():
            self._apply_with_upscale(folder, targets, bg, offset, convert_jpg,
                                     upscale_cfg, upscale_output, overwrite_upscale,
                                     jpg_filename, overwrite_jpg)
            return
        if self.downscale_bg_var.get():
            self._apply_with_downscale(folder, targets, bg, offset, convert_jpg,
                                       jpg_filename, overwrite_jpg)
            return

        try:
            final_name = logic.apply_bg_offset(folder, targets, bg, offset, convert_jpg,
                                               jpg_filename, overwrite_jpg)
        except Exception as e:
            _show_alert(self, "Error", str(e))
            return
        self.notify_done(f"Background updated ({final_name}) and applied to {len(targets)} difficulty file(s).")
        self.refresh()

    def _apply_with_upscale(self, folder, targets, bg, offset, convert_jpg,
                            cfg, output_filename, overwrite_output, jpg_filename, overwrite_jpg):
        install_first = False
        if not logic.waifu2x_available():
            choice = _ask_waifu2x_required_choice(self)
            if choice == "cancel":
                return
            install_first = True  # only "install" remains as a non-cancel choice

        def work(cancel_event):
            if install_first:
                logic.install_waifu2x_bundled()
                if cancel_event.is_set():
                    return None
                self.after(0, lambda: self.notify_done("waifu2x installed — continuing."))
            upscaled = logic.upscale_bg_image(folder, bg, cfg.get("model"), cfg.get("scale"),
                                               cfg.get("format"), cfg.get("denoise"),
                                               output_filename, overwrite_output)
            if cancel_event.is_set():
                return None
            return logic.apply_bg_offset(folder, targets, upscaled, offset, convert_jpg,
                                          jpg_filename, overwrite_jpg)

        def on_success(result):
            if result is None:
                return
            self.notify_done(f"Background upscaled and updated ({result}) and applied to "
                              f"{len(targets)} difficulty file(s).")
            self.refresh()

        def on_error(err_msg):
            _show_alert(self, "Error", err_msg)

        busy_msg = ("Installing waifu2x (may take a few minutes)... Please wait..."
                     if install_first else "Upscaling background with waifu2x... Please wait...")
        self.app.run_cancellable_job(busy_msg, work, on_success=on_success, on_error=on_error,
                                      cancelled_toast="Upscale Cancelled!")

    def _apply_with_downscale(self, folder, targets, bg, offset, convert_jpg,
                              jpg_filename, overwrite_jpg):
        def work(cancel_event):
            downscaled, changed = logic.downscale_bg_image(folder, bg)
            if cancel_event.is_set():
                return None
            final_name = logic.apply_bg_offset(folder, targets, downscaled, offset, convert_jpg,
                                               jpg_filename, overwrite_jpg)
            return final_name, changed

        def on_success(result):
            if result is None:
                return
            final_name, changed = result
            if changed:
                message = f"Background downscaled and updated ({final_name})"
            else:
                message = f"Background did not require downscaling ({final_name})"
            self.notify_done(f"{message} and applied to {len(targets)} difficulty file(s).")
            self.refresh()

        def on_error(err_msg):
            _show_alert(self, "Error", err_msg)

        self.app.run_cancellable_job(
            "Downscaling background... Please wait...", work,
            on_success=on_success, on_error=on_error,
            cancelled_toast="Downscale Cancelled!",
        )



class PreviewWindow(tk.Toplevel):
    """Preview approximating the actual taiko playfield (see
    render_bg_preview): full-width background, cropped vertically, with a
    "y : N" offset readout overlaid on the black playfield bar, matching
    the reference BG-setter-style tool. Drag relatively (click and move —
    each pixel of mouse movement nudges the offset, it doesn't jump to an
    absolute position), scroll the mouse wheel, or use arrow keys; Apply
    writes the offset back into the New Offset field."""

    CANVAS_W = logic.PREVIEW_CANVAS_W
    CANVAS_H = logic.PREVIEW_CANVAS_H

    def __init__(self, parent_frame, folder, bg_file, initial_offset, on_apply):
        super().__init__(parent_frame)
        self.title("BG Offset Preview")
        _position_over_window(self, parent_frame, width=self.CANVAS_W, height=self.CANVAS_H + 56)
        self.resizable(False, False)
        self.folder = folder
        self.bg_file = bg_file
        self.offset = initial_offset
        self.on_apply = on_apply
        self._drag_last_y = None
        # Dragging happens in display pixels, but the stored offset is in
        # osu!'s canonical 854x480 pixel space (what actually gets saved to
        # the .osu file) — convert so 1 canvas pixel of drag feels like 1
        # visual pixel regardless of the preview's display scale.
        self._disp_to_osu = logic.OSU_H / self.CANVAS_H
        self.reverse_var = tk.BooleanVar(value=False)

        self.configure(bg=FRONT_BG)
        top = tk.Frame(self, bg=FRONT_BG)
        top.pack(fill="x")
        _make_accent_button(top, "Apply", self._apply).pack(side="right", padx=10, pady=8)
        top_info = InfoIcon(top, "- Drag the BG vertically to adjust its "
                                  "position and find the ideal offset for your map. "
                                  "You can also use the mouse wheel for finer "
                                  "adjustments.\n"
                                  "- For precise positioning, use the ↑ and ↓ buttons "
                                  "to fine-tune the offset.", align="right")
        top_info.configure(bg=FRONT_BG)
        top_info.pack(side="right", padx=(0, 4), pady=8)
        LightCheckbox(top, "Reverse control", self.reverse_var, bg=FRONT_BG).pack(
            side="left", padx=10, pady=8)

        tk.Frame(self, bg=FRONT_BORDER, height=1).pack(fill="x")

        self.canvas = tk.Canvas(self, width=self.CANVAS_W, height=self.CANVAS_H,
                                 bg="black", highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        # Mouse wheel: Windows/Mac send <MouseWheel> with event.delta;
        # X11/Linux sends <Button-4> (up) / <Button-5> (down) instead.
        self.canvas.bind("<MouseWheel>", self._on_scroll)
        self.canvas.bind("<Button-4>", self._on_scroll)
        self.canvas.bind("<Button-5>", self._on_scroll)
        self.bind("<Up>", lambda e: self._nudge(self._sign()))
        self.bind("<Down>", lambda e: self._nudge(-self._sign()))
        self.bind("<Escape>", lambda e: self.destroy())

        self._clamp_offset()
        self._render()
        self.transient(parent_frame)
        self.lift()
        self.focus_force()
        self.grab_set()

    def _clamp_offset(self):
        img_path = os.path.join(self.folder, self.bg_file)
        lo, hi = logic.get_offset_bounds(img_path)
        self.offset = int(round(max(lo, min(hi, self.offset))))

    def _render(self):
        from PIL import ImageTk
        img_path = os.path.join(self.folder, self.bg_file)
        pil_img = logic.render_bg_preview(img_path, self.offset, self.CANVAS_W, self.CANVAS_H)
        self.tk_img = ImageTk.PhotoImage(pil_img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.tk_img)
        lane_h = round(self.CANVAS_H * logic.TAIKO_LANE_FRAC)
        self.canvas.create_text(self.CANVAS_W // 2, lane_h // 2, text=f"y : {self.offset}",
                                 fill="white", font=("Segoe UI", 24))

    def _on_press(self, event):
        self._drag_last_y = event.y

    def _on_drag(self, event):
        if self._drag_last_y is None:
            self._drag_last_y = event.y
            return
        # Relative movement since the last event, not an absolute jump.
        # Dragging up (event.y decreasing) moves the image up — like
        # grabbing a photo and pulling it up with your finger, revealing
        # more of what's below. That means *decreasing* the offset here
        # (see _crop_to_band: a smaller offset shifts the crop window
        # further down the source image, which is what "the image moved
        # up on screen" looks like).
        delta = self._drag_last_y - event.y
        self._drag_last_y = event.y
        if delta:
            self.offset -= round(delta * self._disp_to_osu) * self._sign()
            self._clamp_offset()
            self._render()

    def _on_scroll(self, event):
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            self._nudge(5 * self._sign())
        elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
            self._nudge(-5 * self._sign())

    def _sign(self):
        return -1 if self.reverse_var.get() else 1

    def _nudge(self, amount):
        self.offset += amount
        self._clamp_offset()
        self._render()

    def _apply(self):
        self.on_apply(self.offset)
        self.destroy()



class Waifu2xConfigWindow(tk.Toplevel):
    """The "Configure" menu behind BG Settings' "Upscale BG" option — four
    LightDropdowns (Model / Scale / Format / Denoise) for the
    waifu2x-ncnn-vulkan upscale. Save writes the choices back through
    App.save_waifu2x_settings (persisted to
    .osu_taiko_helper_waifu2x.json). Modal + dedup-guarded, same as every
    other Toplevel-spawning button in the app."""

    def __init__(self, parent_frame, app):
        super().__init__(parent_frame)
        # Keep the native window hidden while its geometry and controls are
        # created, otherwise Windows briefly maps an empty default-sized
        # Toplevel before it jumps to the configured position.
        self.withdraw()
        self.app = app
        self.title("Upscale BG — Configure")
        self.configure(bg=FRONT_BG)
        _position_over_window(self, parent_frame, width=400, height=372)
        self.resizable(False, False)

        cfg = dict(app.waifu2x_config)
        self.model_var = tk.StringVar(value=cfg.get("model", "CUnet"))
        self.scale_var = tk.StringVar(value=cfg.get("scale", "RC compliance"))
        self.format_var = tk.StringVar(value=cfg.get("format", "jpg"))
        self.denoise_var = tk.StringVar(value=str(cfg.get("denoise", "0")))

        tk.Label(self, text="Upscale BG Configuration", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=20, pady=(18, 4))
        tk.Frame(self, bg=FRONT_BORDER, height=1).pack(fill="x", padx=20, pady=(6, 14))

        def _row(label, var, values, info=None):
            r = tk.Frame(self, bg=FRONT_BG)
            r.pack(fill="x", padx=20, pady=(0, 12))
            tk.Label(r, text=label, bg=FRONT_BG, fg=FRONT_TEXT, font=("Segoe UI", 11),
                     width=8, anchor="w").pack(side="left")
            LightDropdown(r, var, values=values, width=22, page_bg=FRONT_BG).pack(side="left")
            if info:
                ic = InfoIcon(r, info, align="right")
                ic.configure(bg=FRONT_BG)
                ic.pack(side="left", padx=(6, 0))

        _row("Model", self.model_var, logic.WAIFU2X_MODEL_OPTIONS,
             "CUnet works best on anime/art.")
        _row("Scale", self.scale_var, logic.WAIFU2X_SCALE_OPTIONS,
             "RC compliance preserves aspect ratio and scales until width reaches 2560 "
             "or height reaches 1440, whichever comes first")
        _row("Format", self.format_var, logic.WAIFU2X_FORMAT_OPTIONS)
        _row("Denoise", self.denoise_var, logic.WAIFU2X_DENOISE_OPTIONS,
             "-1: disable, 0: a light pass. Higher values removes more compression "
             "artifact and image details")

        btn_row = tk.Frame(self, bg=FRONT_BG)
        btn_row.pack(fill="x", padx=20, pady=(10, 18))
        _make_accent_button(btn_row, "Save", self._save).pack(side="right")
        _make_ghost_button(btn_row, "Cancel", self.destroy).pack(side="right", padx=(0, 8))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.transient(parent_frame.winfo_toplevel())
        self.deiconify()
        self.lift()
        self.focus_force()
        self.grab_set()

    def _save(self):
        self.app.save_waifu2x_settings({
            "model": self.model_var.get(),
            "scale": self.scale_var.get(),
            "format": self.format_var.get(),
            "denoise": self.denoise_var.get(),
        })
        self.destroy()
