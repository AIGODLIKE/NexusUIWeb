# 95 API Quick Reference
<!-- source-sha256: fc06e9e8136471a36688d6fb103cf6650ba674191debd7a1aedcecd21f30eff2 -->

## When to use

Use this when you are unsure about a public API name or its parameters. The first part summarizes common usage; the complete definitions at the end are generated automatically from the public API baseline. When the framework is embedded in an add-on, use the relative import `from .nexus_web import …`.

During ongoing development, use the actual public names in the target add-on's embedded framework first. When the target version differs from this reference, inspect its `nexus_web/__init__.py`, `web.py`, and `ui.py` `__all__` values and the public type definitions in `public.py`; do not upgrade the framework just to use a newer API shown here.

The API blocks below use signature notation, not executable Python. For runnable examples, follow the relevant topic guides.

## Top-level (`nexus_web`)

```text
bind(plugin_id, *, root=None, client_key=None) -> WebPlugin   # Bind the add-on identity and get a handle
register_provider()          # Call from register(): register this copy as a provider candidate
unregister_provider()        # Call from unregister(): withdraw registration (dispose first)
probe_web_runtime_availability() -> WebRuntimeStatus   # Probe the runtime component (starts nothing)
require_web_runtime_available() -> None                # Raise WebOperationError when unavailable
```

## `web` declaration namespace (`nexus_web.web`; creates declarations but does not open windows)

```text
web.local_app(path, *, root=None, auto_reload=False)   # Local page (trusted; bridge injected)
web.dev_server(url)                                     # Loopback development-server page (bridge not injected)
web.remote_page(url)                                    # Open a non-loopback HTTPS website (no Blender bridge)
web.window_size(initial, *, minimum=None, maximum=None, resizable=False, auto_fit=False)
web.window_fill(*, minimum=None, maximum=None, avoid_side_panels=False)
web.window_placement(placement, *, margin=0, offset=(0, 0), padding=8, overflow="shift", stick=False)
   # placement: top_left/top/top_right/left/center/right/bottom_left/bottom/bottom_right
web.window_position(x, y, *, padding=8, overflow="shift", stick=False)
web.browser_state(kind="plugin", name=None)   # plugin/client/window/ephemeral/named
web.area_target(scope="current", *, area_type=None, space_type=None, tree_type=None, existing="error")
web.external_files(*, accept=(common image types), gestures=("drop", "paste"), max_files=16, max_file_bytes=10MB, max_batch_bytes=64MB)
web.resource_imports(*, accept=..., sources=("drop", "paste_files"), ..., directory_recursive=False)
web.resource_exports(*, accept=..., overwrite="confirm")   # confirm/overwrite/rename/error
web.resource_io(*, imports=None, exports=None)             # Mutually exclusive with external_files; local pages only
web.window(app, *, size, title=None, placement=None, browser_state=None,
           transparent=None, external_files=None, resource_io=None, debug_label=None) -> WebWindowSpec
```

## `WebPlugin` (the return value of `bind`)

```text
open_window(window_key, spec, *, target=None, replace_existing=False) -> WebWindowOpenResult
set_window_layout(window_key, *, size=None, placement=None) -> WebWindowState
close_window(window_key) / close_windows(logical_window_key) -> WebWindowCloseResult
browser(window_key) -> WebBrowser      # state()/navigate(url)/back()/forward()/reload()/stop() -> WebWindowState
bridge() -> WebBridge
dispose()                              # Release when unloading/reloading
# Properties: plugin_id / client_key / root / disposed
```

## WebBridge (`plugin.bridge()`)

```text
bridge.action(name, handler=None, *, invalidates=(), permissions=("nexus_web.action.plugin.call",),
              state_guard_keys=())     # handler(payload, context) -> JSON; take requires "nexus_web.resource.write"
bridge.remove_action(name)
bridge.state(key, handler=None, *, shape="item", fields={...}, default_fields=(),
             filterable=(), sortable=(), default_limit=None, max_limit=None, ...)
   # fields is required in practice: {"field_name": {"type": "string"|"number"|"integer"|"boolean"|"object"|"array"|"null"}}
   # handler(query, context) -> JSON; query has fields/filter/sort/limit/raw
bridge.state.invalidate(key)           # Call this to refresh subscriptions after data changes
bridge.event.emit(name, payload=None)  # Push a message from Python to the page
bridge.resource.bytes(key, *, data, mime, ttl_seconds=None, window_key=None) -> ref
bridge.resource.file(key, *, path, mime, ...) -> ref
bridge.resource.image(key, *, image=..., source=..., data=..., path=..., ...) -> ref   # Sources are mutually exclusive
bridge.resource.mesh(key, *, object=..., max_triangles=500000, ...) -> ref
bridge.resource.ref(key, *, window_key=None) -> ref   # Retrieve an existing reference that is still valid
bridge.dispose()
```

## Results and errors

- WebWindowOpenResult: ok, window_key, state, error, message, hint, logical_window_key, and instances (one result per instance).
- WebWindowCloseResult: ok, window_key, closed, error, message, hint, logical_window_key, and instances (one result per instance).
- WebWindowState: status, url, title, loading, can_go_back, can_go_forward, error, message, and hint.
- WebRuntimeStatus: available, status, reason, hint, and can_retry.
- WebOperationError: `.kind` (`WebErrorKind`), `.info`, and `.hint`; `kind` can be: invalid_input / permission_denied / not_found / already_exists / resource_exhausted / runtime_missing / runtime_incompatible / helper_failed / render_failed / navigation_blocked / internal_error.

## Panel helpers (`nexus_web.ui`)

```text
ui.web_runtime_notice(status=None)            # Accepts only the public WebRuntimeStatus; probes when omitted
ui.draw_web_runtime_notice(layout, status=None, ...)   # Draw a runtime component notice in a panel (template usage)
ui.ui_notice(message, ...)                    # Create a general notice object
ui.draw_ui_notice(layout, notice, ...) / ui.draw_ui_message(layout, message, ...)
ui.wrap_ui_text(text, ...)                    # Wrap panel text in Chinese or English
```

## Command line

The syntax below is a CLI reference, not a ready-to-run installation command. For an actual installation, follow [reference 00](00-environment.md): use the environment report’s command, interpreter, and working directory after checking compatibility with the target add-on. Do not append a download-source override to that command.

```text
python -m nexus_web.runtime_downloader install --online [--manifest-url URL] [--json] [--yes]
python -m nexus_web.runtime_downloader install --zip /absolute/path.zip [--json] [--yes]
# Exit codes: 0 success; 1 cancelled; 2 invalid arguments; 10 network; 11 invalid package; 12 in use; 13 installation failed; 14 verification failed
```

<!-- BEGIN GENERATED API -->
## Complete Python public surface (auto-generated)

These definitions come directly from the project's public API baseline and include public names, parameters, return values, type fields, and enums. This is the exact inventory for the framework version used by this Skill; do not edit it manually.

```text
## module nexus_web

class NexusWebError(RuntimeError):
  __init__(<signature-unavailable: ValueError>)

class WebAreaSummary (dataclass frozen slots):
  __init__(area_type: 'str | None', space_type: 'str | None', tree_type: 'str | None', is_current: 'bool' = False) -> None
  area_type: str | None
  space_type: str | None
  tree_type: str | None
  is_current: bool = False

class WebBridge (Protocol):
  action(self, name: 'str', handler: 'WebBridgeActionHandler | None' = None, *, invalidates: 'tuple[str, ...]' = (), permissions: 'tuple[str, ...]' = ('nexus_web.action.plugin.call',), state_guard_keys: 'tuple[str, ...]' = ()) -> 'WebBridgeActionHandler | Callable[[WebBridgeActionHandler], WebBridgeActionHandler]'
  dispose(self) -> 'None'
  @property event(self) -> 'WebBridgeEvent'
  remove_action(self, name: 'str') -> 'None'
  @property resource(self) -> 'WebBridgeResource'
  @property state(self) -> 'WebBridgeState'

WebBridgeActionHandler = collections.abc.Callable[[str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue'], nexus_web.public.WebBridgeContext], str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue']]

class WebBridgeActionResource (Protocol):
  take(self, resource_id: 'str') -> 'WebTakenResource'

class WebBridgeContext (dataclass frozen slots):
  __init__(origin: 'str', user_initiated: 'bool' = True, window_key: 'str | None' = None, resource: 'WebBridgeActionResource' = <factory>) -> None
  origin: str
  user_initiated: bool = True
  window_key: str | None = None
  resource: WebBridgeActionResource = <factory: _unavailable_action_resource>  # repr=False compare=False

class WebBridgeEvent (Protocol):
  emit(self, name: 'str', payload: 'WebEventPayload' = None) -> 'None'

class WebBridgeResource (Protocol):
  bytes(self, key: 'str', *, data: 'bytes | bytearray | memoryview', mime: 'str', kind: 'WebResourceFileKind' = 'binary', window_key: 'str | None' = None, ttl_seconds: 'float | None' = None) -> 'WebResourceRef'
  file(self, key: 'str', *, path: 'Path | str', mime: 'str', kind: 'WebResourceFileKind' = 'binary', window_key: 'str | None' = None, ttl_seconds: 'float | None' = None) -> 'WebResourceRef'
  image(self, key: 'str', *, mime: 'str' = 'application/octet-stream', data: 'bytes | bytearray | memoryview | None' = None, path: 'Path | str | None' = None, image: 'WebResourceImageSource | None' = None, source: 'WebResourceImageSource | None' = None, format: 'WebResourceImageFormat' = 'bytes', window_key: 'str | None' = None, ttl_seconds: 'float | None' = None) -> 'WebResourceRef'
  mesh(self, key: 'str', *, object: 'WebResourceMeshObjectSource | None' = None, mesh: 'WebResourceMeshSource | None' = None, depsgraph: 'object | None' = None, object_matrix: 'object | None' = None, max_triangles: 'int' = 500000, window_key: 'str | None' = None, ttl_seconds: 'float | None' = None) -> 'WebResourceRef'
  ref(self, key: 'str', *, window_key: 'str | None' = None) -> 'WebResourceRef'

class WebBridgeState (Protocol):
  __call__(self, key: 'str', handler: 'WebStateHandler | None' = None, *, shape: 'WebStateShape' = 'item', fields: 'Mapping[str, WebStateFieldSchema] | None' = None, default_fields: 'tuple[str, ...]' = (), filterable: 'tuple[str, ...]' = (), sortable: 'tuple[str, ...]' = (), default_limit: 'int | None' = None, max_limit: 'int | None' = None, permissions: 'tuple[str, ...]' = ('nexus_web.state.plugin.read',), sensitivity: 'WebStateSensitivity' = 'safe_metadata') -> 'WebStateHandler | Callable[[WebStateHandler], WebStateHandler]'
  invalidate(self, key: 'str') -> 'None'

class WebBrowser (dataclass frozen slots):
  back(self) -> 'WebWindowState'
  forward(self) -> 'WebWindowState'
  navigate(self, url: 'str') -> 'WebWindowState'
  page_translation(self, action: 'str', *, task: 'str' = '', rows: 'list[dict[str, object]] | None' = None) -> 'dict[str, object]'
  reload(self) -> 'WebWindowState'
  state(self) -> 'WebWindowState'
  stop(self) -> 'WebWindowState'

class WebDragFeedback (dataclass frozen slots):
  __init__(allowed: 'bool', label: 'str' = '', marker: 'tuple[float, float] | None' = None, bounds: 'tuple[float, float, float, float] | None' = None) -> None
  allowed: bool
  label: str = ''
  marker: tuple[float, float] | None = None
  bounds: tuple[float, float, float, float] | None = None

class WebDragPreview (dataclass frozen slots):
  __init__(path: 'Path | str', size: 'tuple[float, float]' = (180.0, 180.0), opacity: 'float' = 0.65, offset: 'tuple[float, float]' = (18.0, -18.0)) -> None
  path: Path | str
  size: tuple[float, float] = (180.0, 180.0)
  opacity: float = 0.65
  offset: tuple[float, float] = (18.0, -18.0)

class WebDragState (dataclass frozen slots):
  __init__(drag_id: 'str', phase: "Literal['dragging', 'dropped', 'cancelled']", target: 'WebDragTarget | None' = None, reason: 'str' = '') -> None
  drag_id: str
  phase: Literal['dragging', 'dropped', 'cancelled']
  target: WebDragTarget | None = None
  reason: str = ''

class WebDragTarget (dataclass frozen slots):
  __init__(window_pointer: 'int', area_pointer: 'int', area_type: 'str', x: 'float', y: 'float', over_web: 'bool' = False, window_key: 'str | None' = None, web_x: 'float | None' = None, web_y: 'float | None' = None, region_pointer: 'int | None' = None) -> None
  window_pointer: int
  area_pointer: int
  area_type: str
  x: float
  y: float
  over_web: bool = False
  window_key: str | None = None
  web_x: float | None = None
  web_y: float | None = None
  region_pointer: int | None = None

WebDragValidator = collections.abc.Callable[[nexus_web.contracts.drag.WebDragTarget | None], nexus_web.contracts.drag.WebDragFeedback]

class WebErrorInfo (dataclass frozen slots):
  __init__(kind: 'WebErrorKind', message: 'str', hint: 'str | None' = None) -> None
  kind: WebErrorKind
  message: str
  hint: str | None = None

class WebErrorKind (StrEnum):
  INVALID_INPUT = 'invalid_input'
  PERMISSION_DENIED = 'permission_denied'
  NOT_FOUND = 'not_found'
  ALREADY_EXISTS = 'already_exists'
  RESOURCE_EXHAUSTED = 'resource_exhausted'
  RUNTIME_MISSING = 'runtime_missing'
  RUNTIME_INCOMPATIBLE = 'runtime_incompatible'
  HELPER_FAILED = 'helper_failed'
  RENDER_FAILED = 'render_failed'
  NAVIGATION_BLOCKED = 'navigation_blocked'
  INTERNAL_ERROR = 'internal_error'

WebEventPayload = str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue']

WebJSONScalar = str | int | float | bool | None

WebJSONValue = str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue']

class WebOperationError(NexusWebError):
  __init__(info: 'WebErrorInfo') -> 'None'
  hint: str | None
  info: WebErrorInfo
  kind: WebErrorKind

class WebPlugin:
  begin_drag(self, window_key: 'str', *, preview: 'WebDragPreview', mode: "Literal['release', 'click']" = 'release', hide_source: 'bool' = False, validate_target: 'WebDragValidator | None' = None) -> 'WebDragState'
  bridge(self) -> 'WebBridge'
  browser(self, window_key: 'str') -> 'WebBrowser'
  cancel_drag(self, drag_id: 'str') -> 'WebDragState | None'
  @property client_key(self) -> 'str'
  close_window(self, window_key: 'str', *, reason: 'str' = 'window_close') -> 'WebWindowCloseResult'
  close_windows(self, logical_window_key: 'str', *, reason: 'str' = 'window_close') -> 'WebWindowCloseResult'
  dispose(self) -> 'None'
  @property disposed(self) -> 'bool'
  drag_state(self, drag_id: 'str') -> 'WebDragState | None'
  is_window_hidden(self, window_key: 'str') -> 'bool'
  open_window(self, window_key: 'str', spec: 'WebWindowSpec', *, target: 'WebAreaTarget | None' = None, replace_existing: 'bool' = False) -> 'WebWindowOpenResult'
  @property plugin_id(self) -> 'str'
  @property root(self) -> 'Path | None'
  set_window_layout(self, window_key: 'str', *, size: 'WebWindowSize | tuple[int, int] | None' = None, placement: 'WebWindowPlacement | None' = None) -> 'WebWindowState'
  show_window(self, window_key: 'str') -> 'bool'

WebResourceFileKind = typing.Literal['binary', 'text']

WebResourceImageFormat = typing.Literal['bytes', 'rgba32f']

class WebResourceImagePixels (Protocol):
  foreach_get(self, target: 'MutableSequence[float]') -> 'None'

class WebResourceImageSource (Protocol):
  @property pixels(self) -> 'WebResourceImagePixels'
  @property size(self) -> 'Sequence[int]'

class WebResourceMeshObjectSource (Protocol):
  evaluated_get(self, depsgraph: 'object') -> 'object'
  @property matrix_world(self) -> 'object'
  to_mesh(self) -> 'object'
  to_mesh_clear(self) -> 'None'

class WebResourceMeshSource (Protocol):
  calc_loop_triangles(self) -> 'None'
  @property corner_normals(self) -> 'object'
  @property loop_triangles(self) -> 'object'
  @property loops(self) -> 'object'
  @property uv_layers(self) -> 'object'
  @property vertices(self) -> 'object'

WebResourceRef = dict[str, str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue']]

class WebRuntimeStatus (dataclass frozen slots):
  __init__(available: 'bool', status: 'str', reason: 'str', hint: 'str | None' = None, can_retry: 'bool' = False) -> None
  available: bool
  status: str
  reason: str
  hint: str | None = None
  can_retry: bool = False

class WebStateContext (dataclass frozen slots):
  __init__(origin: 'str', window_key: 'str | None' = None) -> None
  origin: str
  window_key: str | None = None

class WebStateFieldSchema:
  __init__(<signature-unavailable: ValueError>)
  enum: ForwardRef('NotRequired[tuple[WebJSONScalar, ...]]', module='nexus_web.public')
  nullable: ForwardRef('NotRequired[bool]', module='nexus_web.public')
  permissions: ForwardRef('NotRequired[tuple[str, ...]]', module='nexus_web.public')
  sensitivity: ForwardRef('NotRequired[WebStateSensitivity]', module='nexus_web.public')
  type: ForwardRef('NotRequired[WebStateFieldType]', module='nexus_web.public')

WebStateFieldType = typing.Literal['string', 'number', 'integer', 'boolean', 'object', 'array', 'null']

WebStateHandler = collections.abc.Callable[[nexus_web.public.WebStateQuery, nexus_web.public.WebStateContext], str | int | float | bool | None | list['WebJSONValue'] | dict[str, 'WebJSONValue']]

class WebStateQuery (dataclass frozen slots):
  __init__(fields: 'tuple[str, ...]', filter: 'Mapping[str, WebJSONValue]', sort: 'tuple[WebJSONValue, ...]', limit: 'int | None', raw: 'Mapping[str, WebJSONValue]') -> None
  fields: tuple[str, ...]
  filter: Mapping[str, WebJSONValue]
  sort: tuple[WebJSONValue, ...]
  limit: int | None
  raw: Mapping[str, WebJSONValue]

WebStateSensitivity = typing.Literal['safe_metadata', 'user_content']

WebStateShape = typing.Literal['item', 'list']

class WebTakenResource (dataclass frozen slots):
  __init__(resource_id: 'str', path: 'Path', mime: 'str', byte_length: 'int') -> None
  resource_id: str
  path: Path
  mime: str
  byte_length: int

class WebWindowCloseInstance (dataclass frozen slots):
  __init__(ok: 'bool', logical_window_key: 'str', window_key: 'str', closed: 'bool', error: 'WebErrorKind | None' = None, message: 'str' = '', hint: 'str | None' = None) -> None
  ok: bool
  logical_window_key: str
  window_key: str
  closed: bool
  error: WebErrorKind | None = None
  message: str = ''
  hint: str | None = None

class WebWindowCloseResult (dataclass frozen slots):
  __init__(ok: 'bool', window_key: 'str', closed: 'bool', error: 'WebErrorKind | None' = None, message: 'str' = '', hint: 'str | None' = None, logical_window_key: 'str | None' = None, instances: 'tuple[WebWindowCloseInstance, ...]' = ()) -> None
  ok: bool
  window_key: str
  closed: bool
  error: WebErrorKind | None = None
  message: str = ''
  hint: str | None = None
  logical_window_key: str | None = None
  instances: tuple[WebWindowCloseInstance, ...] = ()

class WebWindowInstance (dataclass frozen slots):
  __init__(ok: 'bool', logical_window_key: 'str', window_key: 'str', state: 'WebWindowState | None', target_index: 'int', target: 'WebAreaSummary | None', action: 'WebWindowInstanceAction | None' = None, error: 'WebErrorKind | None' = None, message: 'str' = '') -> None
  ok: bool
  logical_window_key: str
  window_key: str
  state: WebWindowState | None
  target_index: int
  target: WebAreaSummary | None
  action: WebWindowInstanceAction | None = None
  error: WebErrorKind | None = None
  message: str = ''

WebWindowInstanceAction = typing.Literal['opened', 'reused']

class WebWindowOpenResult (dataclass frozen slots):
  __init__(ok: 'bool', window_key: 'str', state: 'WebWindowState | None', error: 'WebErrorKind | None' = None, message: 'str' = '', hint: 'str | None' = None, logical_window_key: 'str | None' = None, instances: 'tuple[WebWindowInstance, ...]' = ()) -> None
  ok: bool
  window_key: str
  state: WebWindowState | None
  error: WebErrorKind | None = None
  message: str = ''
  hint: str | None = None
  logical_window_key: str | None = None
  instances: tuple[WebWindowInstance, ...] = ()

class WebWindowState (dataclass frozen slots):
  __init__(status: 'str', url: 'str | None', title: 'str | None', loading: 'bool', can_go_back: 'bool', can_go_forward: 'bool', error: 'WebErrorKind | None', message: 'str', hint: 'str | None' = None) -> None
  status: str
  url: str | None
  title: str | None
  loading: bool
  can_go_back: bool
  can_go_forward: bool
  error: WebErrorKind | None
  message: str
  hint: str | None = None

def bind(plugin_id: 'str', *, root: 'Path | str | None' = None, client_key: 'str | None' = None) -> 'WebPlugin'

def probe_web_runtime_availability() -> 'WebRuntimeStatus'

def register_provider() -> 'None'

def require_web_runtime_available() -> 'None'

def unregister_provider() -> 'None'

web = <module 'nexus_web.web'>

## module nexus_web.web

def area_target(scope: 'WebAreaScope' = 'current', *, area_type: 'str | None' = None, space_type: 'str | None' = None, tree_type: 'str | None' = None, existing: 'WebExistingPolicy' = 'error') -> 'WebAreaTarget'

def browser_state(kind: 'WebBrowserStateKind' = 'plugin', name: 'str | None' = None) -> 'WebBrowserStateSpec'

def dev_server(url: 'str') -> 'WebDevServerApp'

def external_files(*, accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml'), gestures: 'tuple[WebExternalFileGesture, ...]' = ('drop', 'paste'), max_files: 'int' = 16, max_file_bytes: 'int' = 10485760, max_batch_bytes: 'int' = 67108864) -> 'WebExternalFilesSpec'

def local_app(path: 'str', *, root: 'Path | str | None' = None, auto_reload: 'bool' = False) -> 'WebLocalApp'

def remote_page(url: 'str') -> 'WebRemotePageApp'

def resource_exports(*, accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'application/json', 'text/plain', 'application/octet-stream'), max_file_bytes: 'int' = 67108864, max_batch_bytes: 'int' = 201326592, overwrite: 'WebResourceOverwritePolicy' = 'confirm') -> 'WebResourceExportsSpec'

def resource_imports(*, accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml'), sources: 'tuple[WebResourceImportSource, ...]' = ('drop', 'paste_files'), max_files: 'int' = 16, max_file_bytes: 'int' = 10485760, max_batch_bytes: 'int' = 67108864, directory_recursive: 'bool' = False, max_directory_files: 'int' = 256) -> 'WebResourceImportsSpec'

def resource_io(*, imports: 'WebResourceImportsSpec | None' = None, exports: 'WebResourceExportsSpec | None' = None) -> 'WebResourceIOSpec'

def window(app: 'WebWindowApp', *, size: 'WebWindowSize', title: 'str | None' = None, placement: 'WebWindowPlacement | None' = None, browser_state: 'WebBrowserStateSpec | None' = None, transparent: 'bool | None' = None, external_files: 'WebExternalFilesSpec | None' = None, resource_io: 'WebResourceIOSpec | None' = None, debug_label: 'str | None' = None) -> 'WebWindowSpec'

def window_fill(*, minimum: 'tuple[int, int] | None' = None, maximum: 'tuple[int, int] | None' = None, avoid_side_panels: 'bool' = False) -> 'WebWindowSize'

def window_placement(placement: 'str', *, margin: 'int | float | tuple[int | float, int | float]' = 0, offset: 'tuple[int | float, int | float]' = (0, 0), padding: 'int | float' = 8, overflow: 'WebWindowOverflowMode' = 'shift', stick: 'bool' = False) -> 'WebWindowPlacement'

def window_position(x: 'int | float', y: 'int | float', *, padding: 'int | float' = 8, overflow: 'WebWindowOverflowMode' = 'shift', stick: 'bool' = False) -> 'WebWindowPlacement'

def window_size(initial: 'tuple[int, int]', *, minimum: 'tuple[int, int] | None' = None, maximum: 'tuple[int, int] | None' = None, resizable: 'bool' = False, auto_fit: 'bool' = False, avoid_side_panels: 'bool | None' = None) -> 'WebWindowSize'

## module nexus_web.ui

class WebUINotice (dataclass frozen slots):
  __init__(code: 'str', severity: 'WebUINoticeSeverity', message: 'str', title: 'str' = '', retryable: 'bool' = False) -> None
  code: str
  severity: WebUINoticeSeverity
  message: str
  title: str = ''
  retryable: bool = False

WebUINoticeSeverity = typing.Literal['info', 'warning', 'error']

def draw_ui_message(layout: 'object', message: 'str', *, code: 'str' = 'ui_message', severity: 'WebUINoticeSeverity' = 'info', title: 'str' = '', width: 'int' = 72, max_lines: 'int | None' = None, boxed: 'bool' = True) -> 'bool'

def draw_ui_notice(layout: 'object', notice: 'WebUINotice', *, width: 'int' = 72, max_lines: 'int | None' = None, boxed: 'bool' = True) -> 'bool'

def draw_web_runtime_notice(layout: 'object', status: 'WebRuntimeStatus | None' = None, *, width: 'int' = 72, max_lines: 'int | None' = None, boxed: 'bool' = True) -> 'bool'

def ui_notice(message: 'str', *, code: 'str' = 'ui_notice', severity: 'WebUINoticeSeverity' = 'info', title: 'str' = '', retryable: 'bool' = False) -> 'WebUINotice'

def web_runtime_notice(status: 'WebRuntimeStatus | None' = None) -> 'WebUINotice | None'

def wrap_ui_text(text: 'str', *, width: 'int' = 72, max_lines: 'int | None' = None, placeholder: 'str' = '...') -> 'tuple[str, ...]'

## extra-locked public surface (types exposed via public signatures)

class WebDevServerApp (dataclass frozen slots):
  __init__(url: 'str') -> None
  url: str

class WebLocalApp (dataclass frozen slots):
  __init__(path: 'str', root: 'Path | str | None' = None, auto_reload: 'bool' = False) -> None
  path: str
  root: Path | str | None = None
  auto_reload: bool = False

class WebRemotePageApp (dataclass frozen slots):
  __init__(url: 'str') -> None
  url: str

WebWindowApp = nexus_web.contracts.source.WebLocalApp | nexus_web.contracts.source.WebDevServerApp | nexus_web.contracts.source.WebRemotePageApp

WebAreaScope = typing.Literal['current', 'same_type']

class WebAreaTarget (dataclass frozen slots):
  __init__(scope: 'WebAreaScope' = 'current', area_type: 'str | None' = None, space_type: 'str | None' = None, tree_type: 'str | None' = None, existing: 'WebExistingPolicy' = 'error') -> None
  scope: WebAreaScope = 'current'
  area_type: str | None = None
  space_type: str | None = None
  tree_type: str | None = None
  existing: WebExistingPolicy = 'error'

WebBrowserStateKind = typing.Literal['plugin', 'client', 'window', 'ephemeral', 'named']

class WebBrowserStateSpec (dataclass frozen slots):
  __init__(kind: 'WebBrowserStateKind' = 'plugin', name: 'str | None' = None) -> None
  kind: WebBrowserStateKind = 'plugin'
  name: str | None = None

WebExistingPolicy = typing.Literal['error', 'reuse']

WebExternalFileGesture = typing.Literal['drop', 'paste']

class WebExternalFilesSpec (dataclass frozen slots):
  __init__(accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml'), gestures: 'tuple[WebExternalFileGesture, ...]' = ('drop', 'paste'), max_files: 'int' = 16, max_file_bytes: 'int' = 10485760, max_batch_bytes: 'int' = 67108864) -> None
  accept: tuple[str, ...] = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml')
  gestures: tuple[WebExternalFileGesture, ...] = ('drop', 'paste')
  max_files: int = 16
  max_file_bytes: int = 10485760
  max_batch_bytes: int = 67108864

class WebResourceExportsSpec (dataclass frozen slots):
  __init__(accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'application/json', 'text/plain', 'application/octet-stream'), max_file_bytes: 'int' = 67108864, max_batch_bytes: 'int' = 201326592, overwrite: 'WebResourceOverwritePolicy' = 'confirm') -> None
  accept: tuple[str, ...] = ('image/png', 'image/jpeg', 'application/json', 'text/plain', 'application/octet-stream')
  max_file_bytes: int = 67108864
  max_batch_bytes: int = 201326592
  overwrite: WebResourceOverwritePolicy = 'confirm'

class WebResourceIOSpec (dataclass frozen slots):
  __init__(imports: 'WebResourceImportsSpec | None' = None, exports: 'WebResourceExportsSpec | None' = None) -> None
  imports: WebResourceImportsSpec | None = None
  exports: WebResourceExportsSpec | None = None

WebResourceImportSource = typing.Literal['drop', 'paste_files', 'paste_image', 'pick_files', 'import_directory']

class WebResourceImportsSpec (dataclass frozen slots):
  __init__(accept: 'tuple[str, ...]' = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml'), sources: 'tuple[WebResourceImportSource, ...]' = ('drop', 'paste_files'), max_files: 'int' = 16, max_file_bytes: 'int' = 10485760, max_batch_bytes: 'int' = 67108864, directory_recursive: 'bool' = False, max_directory_files: 'int' = 256) -> None
  accept: tuple[str, ...] = ('image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/svg+xml')
  sources: tuple[WebResourceImportSource, ...] = ('drop', 'paste_files')
  max_files: int = 16
  max_file_bytes: int = 10485760
  max_batch_bytes: int = 67108864
  directory_recursive: bool = False
  max_directory_files: int = 256

WebResourceOverwritePolicy = typing.Literal['confirm', 'overwrite', 'rename', 'error']

WebWindowOverflowMode = typing.Literal['none', 'shift']

class WebWindowPlacement (dataclass frozen slots):
  __init__(mode: 'WebWindowPlacementMode', placement: 'WebWindowPlacementName | None' = None, position: 'tuple[float, float] | None' = None, container: 'WebWindowPlacementContainer' = 'area', margin: 'tuple[float, float]' = (0.0, 0.0), offset: 'tuple[float, float]' = (0.0, 0.0), padding: 'float' = 8.0, overflow: 'WebWindowOverflowMode' = 'shift', stick: 'bool' = False) -> None
  mode: WebWindowPlacementMode
  placement: WebWindowPlacementName | None = None
  position: tuple[float, float] | None = None
  container: WebWindowPlacementContainer = 'area'
  margin: tuple[float, float] = (0.0, 0.0)
  offset: tuple[float, float] = (0.0, 0.0)
  padding: float = 8.0
  overflow: WebWindowOverflowMode = 'shift'
  stick: bool = False

WebWindowPlacementContainer = typing.Literal['area']

WebWindowPlacementMode = typing.Literal['placement', 'position']

WebWindowPlacementName = typing.Literal['top_left', 'top', 'top_right', 'left', 'center', 'right', 'bottom_left', 'bottom', 'bottom_right']

class WebWindowSize (dataclass frozen slots):
  __init__(initial: 'tuple[int, int]', minimum: 'tuple[int, int] | None' = None, maximum: 'tuple[int, int] | None' = None, resizable: 'bool' = False, auto_fit: 'bool' = False, avoid_side_panels: 'bool | None' = None, fill_area: 'bool | None' = None) -> None
  initial: tuple[int, int]
  minimum: tuple[int, int] | None = None
  maximum: tuple[int, int] | None = None
  resizable: bool = False
  auto_fit: bool = False
  avoid_side_panels: bool | None = None
  fill_area: bool | None = None

class WebWindowSpec (dataclass frozen slots):
  __init__(app: 'WebWindowApp', size: 'WebWindowSize', title: 'str | None' = None, placement: 'WebWindowPlacement | None' = None, browser_state: 'WebBrowserStateSpec | None' = None, transparent: 'bool | None' = None, external_files: 'WebExternalFilesSpec | None' = None, resource_io: 'WebResourceIOSpec | None' = None, debug_label: 'str | None' = None) -> None
  app: WebWindowApp
  size: WebWindowSize
  title: str | None = None
  placement: WebWindowPlacement | None = None
  browser_state: WebBrowserStateSpec | None = None
  transparent: bool | None = None
  external_files: WebExternalFilesSpec | None = None
  resource_io: WebResourceIOSpec | None = None
  debug_label: str | None = None
```
<!-- END GENERATED API -->
