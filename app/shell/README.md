# Application shell module map

`main.py` remains the executable entry point and re-exports the original module
names for existing callers. The shell implementation lives here:

| Module | Responsibility |
| --- | --- |
| `app.py` | App composition, startup, close handling and small setting setters |
| `constants.py` | App identity, update repository, shell palette and sidebar categories |
| `config.py` | User config paths, load/save functions, defaults and Songs folder discovery |
| `helpers.py` | Text truncation, popup positioning and title-bar tooltips |
| `chrome.py` | Title bar, fonts, icon, focus handling and responsive title layout |
| `navigation.py` | Main body, sidebar rendering and tool creation/switching |
| `maps.py` | Map selection, live osu! detection, metadata display and map links |
| `search.py` | Tool/song search and live dropdown interaction |
| `indexing.py` | Song indexing, cache use, cancellation and index status controls |
| `settings.py` | Settings and first-time setup windows |
| `jobs.py` | Cancellable worker jobs and busy overlays |
| `updates.py` | Update checks/downloads, restart logic and update prompts |

`App` composes responsibility-specific mixins around one `tk.Tk` instance. Mixins
have no constructors; startup remains in `App.__init__`. Existing method names,
callbacks and shared instance state stay the same. This keeps tool frames' `app`
interface and calls such as `App.run_cancellable_job(...)` compatible.

Dependencies flow toward `config`, `constants` and `helpers`. Shell modules never
import `main` or `screens`; UI components are imported from their owning `ui`
modules, usually lazily as before. Config files retain their existing locations
and formats. The icon remains next to `main.py` in source runs, or in
`sys._MEIPASS` when frozen. The explicit imports are discoverable by PyInstaller;
the build command is unchanged.

For new code, import from the owning module. When mocking a dependency, patch
where it is looked up, such as `shell.chrome._truncate_to_width`,
`shell.app.load_osu_folder_config`, or `shell.config.CONFIG_PATH`. The `main`
compatibility exports preserve object identity but are not alternate mutable
namespaces for configuration or monkeypatching.
