"""Compatibility imports for the UI, now organized by responsibility in ``ui/``.

Existing ``from screens import ...`` callers can keep using the same names.
New UI code should import directly from its owning module; see ui/README.md.
"""

import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from array import array
import webbrowser
from fractions import Fraction
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog
from tkinter import font as tkfont
import osu_parser
import tools_logic as logic
from scrollbars import AutoHideScrollbar
from bass_audio import BassPlayer
from playback_audio import PreparedAudioCache
from ui.section_divider import SectionDividerFrame, SongPartDivisionWindow, SectionGroupsWindow

from ui.theme import (
    DIVISORS,
    FRONT_BG,
    FRONT_CARD_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    FRONT_GRADIENT_START,
    FRONT_GRADIENT_END,
    LIGHT_ACCENT,
    LIGHT_ACCENT_HOVER,
    LIGHT_ACCENT_SOFT,
)
from ui.widgets import (
    _style_light_body,
    _make_light_entry,
    _kill_button_focus,
    _make_accent_button,
    _make_ghost_button,
    _render_gradient_text,
    InfoIcon,
    _add_hover_tooltip,
    _position_over_window,
    _rounded_rect_points,
    _draw_rounded_rect,
    _IndexProgressBar,
    _open_context_menu,
    _context_menu_global_bound,
    _close_any_open_context_menu,
    _on_any_click_for_context_menu,
    _show_light_context_menu,
    RoundedCard,
    _checkbox_icon_cache,
    _render_checkbox_icon,
    LightCheckbox,
    LightRadiobutton,
    LightSpinner,
    LightDropdown,
    LightEntry,
    LightSwitch,
    _TransportButton,
)
from ui.notifications import (
    _notification_icon_image,
    show_toast,
)
from ui.dialogs import (
    _reveal_in_explorer,
    _DialogChoiceButton,
    _ask_choice_dialog,
    _confirm_partial_diff_apply,
    _ask_silence_quality_choice,
    _ask_ffmpeg_required_choice,
    _ask_mpv_required_choice,
    _ask_realesrgan_required_choice,
    _show_alert,
    _ask_yesno,
    _ask_okcancel,
    _ask_yesnocancel,
)
from ui.inputs import (
    _scale_value_at_x,
    _PARTIAL_TIME_RE,
    _validate_partial_time,
    _paste_time_field,
    add_header,
    _fmt_ms_timestamp,
    _parse_ms_timestamp,
)
from ui.coordinates import (
    CoordinateEditorWindow,
)
from ui.scrolling import (
    _wheel_belongs_to_page,
    make_scrollable_toplevel_body,
)
from ui.search import (
    SongSearchResultsWindow,
    SongSearchDropdown,
)
from ui.base import (
    _DiffSelectionGroup,
    DiffCheckList,
    DiffRadioList,
    BaseToolFrame,
)
from ui.front_page import (
    FrontPage,
)
from ui.metadata import (
    MetadataManagerFrame,
)
from ui.copy_tools import (
    CopySection,
    KiaiEditorFrame,
)
from ui.map_cleaner import (
    MapCleanerFrame,
)
from ui.timing_controls import (
    TimingOffsetControls,
)
from ui.audio import (
    OffsetShifterFrame,
    AudioVolumePreviewWindow,
)
from ui.timing import (
    TimingEditorFrame,
)
from ui.background import (
    BgOffsetShifterFrame,
    PreviewWindow,
    BgUpscaleConfigWindow,
)
from ui.video import (
    VideoPreviewWindow,
    VideoOffsetShifterFrame,
)
from ui.pattern_card import (
    PatternCard,
)
from ui.pattern_editor import (
    ManualPatternWindow,
)
from ui.pattern_gallery import (
    PatternGalleryFrame,
)
from ui.filename import (
    FileNameCheckerFrame,
)
from ui.volume import (
    EarlyVolumeSettingFrame,
    VolumeEditorFrame,
)
