# UI module map

`main.py` starts the application shell in `shell/`. This package owns tool interfaces and their
shared tkinter components. `screens.py` re-exports the original names so existing
imports continue to work. New code should import from the modules below.

| Module | Responsibility |
| --- | --- |
| `theme.py` | Palette and shared divisor choices |
| `widgets.py` | Light controls, cards, tooltips, button factories, drawn icons |
| `notifications.py` | Toast banners and notification artwork |
| `dialogs.py` | Alerts, choices, confirmation and dependency prompts |
| `inputs.py` | Timestamp parsing/validation, scale helpers, section headers |
| `scrolling.py` | Scrollable popup bodies and wheel routing |
| `base.py` | BaseToolFrame and difficulty selection lists |
| `search.py` | Song search dropdown and legacy results window |
| `coordinates.py` | Coordinate editor popup |
| `front_page.py` | Startup page |
| `metadata.py` | Metadata Manager |
| `copy_tools.py` | Shared CopySection and Kiai Editor |
| `map_cleaner.py` | Map Cleaner |
| `audio.py` | Audio Settings and volume preview popup |
| `timing_controls.py` | Basic offset controls shared with the timing editor |
| `timing.py` | Offset/Timing Editor, timeline, waveform and playback |
| `background.py` | Background Settings, offset preview and upscale configuration |
| `video.py` | Video Settings and video preview |
| `pattern_card.py` | Pattern thumbnails and their selection/context-menu controls |
| `pattern_editor.py` | Manual pattern editor popup |
| `pattern_gallery.py` | Pattern library, capture, insert and gallery dragging |
| `filename.py` | Filename Checker |
| `volume.py` | Volume Editor and early-volume adjustments |
| `section_divider.py` | Mapset-wide divisions, identical-section grouping, density targets, timelines and playback |
| `section_intensity.py` | One selected strain/density curve over the shared section timeline and playback shell |

Dependencies flow from tool modules to shared components; modules here must not
import `screens.py` or `main.py`. Beatmap transformations remain in
`logic/` (`tools_logic.py` re-exports them), and the screens still handle saves and user feedback.

Source assets (`icon.png`, `tick1.wav`, `tick2.wav`) remain in `app/`, one directory
above this package. Frozen builds continue to resolve them from `sys._MEIPASS`.
The explicit imports in `screens.py` let PyInstaller discover every module.

When mocking a helper, patch the name in the module that uses it, for example
`ui.background._ask_choice_dialog` or `ui.base.show_toast`. Re-exported classes and
shared widget caches retain their identity through `screens.py`.
