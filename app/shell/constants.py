"""Constants components for the application shell."""

APP_TITLE = "osu!taiko Mapping Tools"

APP_VERSION = "2.05"

UPDATE_REPO = "meyyosu/osutaikomappingtools"

UPDATE_API_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"

# Shell palette for the title bar and sidebar; tool colors live in ui.theme.
UI_BG = "#ffffff"

UI_SOFT = "#f2f3f8"

UI_SOFT_HOVER = "#e8eaf5"

UI_BORDER = "#e9e9f1"

UI_TEXT = "#22252f"

UI_TEXT_MUTED = "#8b8fa3"

UI_ACCENT = "#4f46e5"

UI_ACCENT_HOVER = "#433bd0"

UI_ACCENT_SOFT = "#eef0fd"

SIDEBAR_CATEGORIES = [
    ("Mapset", ("Metadata Manager", "Filename Checker", "Map Cleaner")),
    ("Timing & Effects", ("Offset/Timing Editor", "Kiai Editor", "Volume Editor")),
    ("Objects", ("Pattern Gallery",)),
    ("Assets", ("Audio Settings", "Background Settings", "Video Settings")),
    ("REFERENCING", ("Section Division", "Difficulty Strain Analysis")),
]

SIDEBAR_ITEMS = [item for _, items in SIDEBAR_CATEGORIES for item in items]
