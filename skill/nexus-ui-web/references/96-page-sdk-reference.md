# 96 Page SDK Quick Reference
<!-- source-sha256: 94bea0ab51650862bbd5bd2db1987e5348153cc85b0f4f5053cfb9cc439dc14f -->

## When to use

Use this when writing a page (JS) and looking up available page-side APIs. The first part summarizes common usage; the complete definitions at the end are generated automatically from the public type files in `websdk`.

During ongoing development, first inspect `nexus_web/websdk/*.d.ts` in the target add-on's embedded framework. When the target version differs from this reference, follow the target version; do not upgrade the framework just to use a newer API shown here.

## Injection and handshake (automatically injected into trusted local pages; no script tag required)

```js
const webui = window.acquireNexusWebUI();        // Main entry point (the SDK can only be obtained this way)
await webui.ready();                             // Complete the handshake (optional; calls wait automatically)
// You can also await window.whenNexusWebUIReady() for injection to finish—but it fulfills with readiness information
// (WebUIReadyInfo: protocolVersion/features, etc.), not the SDK! Calling .action/.state on it
// reports "Cannot read properties of undefined (reading 'call')". After it is ready, still obtain the SDK with
// window.acquireNexusWebUI().
```

Call `webui.dispose()` only when the page is truly finished using the SDK; do not dispose it immediately after the handshake.

## Core APIs (`webui.*`)

The following block uses signature notation, not executable JavaScript. See the topic guides for runnable examples.

```text
webui.action.call(name, payload?, options?) -> Promise<result>         // Call a Python action
webui.action.callWithResource(name, { resource, mime?, params? }) -> Promise<result>
                                                                       // Include a file attachment (the framework adds resourceId)

webui.state.get(key, query?) -> Promise<{ canonicalKey, snapshot }>    // Read once; snapshot.items / snapshot.item
webui.state.describe(key?) -> Promise<state description>               // Inspect available state and fields
webui.state.subscribe(key, query, handler) -> Promise<handle>          // Subscribe to updates
webui.state.unsubscribe(handle) -> Promise<{ unsubscribed }>
webui.state.store(key, query?, { shape: "list" | "item" })             // Return a reactive store synchronously (for adapters)
// Query shape: { fields, filter, sort, limit, cursor, id, ids }

webui.event.on(name, handler) -> Promise<handle>                        // Receive messages pushed from Python
webui.lifecycle.on(kind, handler) -> handle                             // kind: ready/stale/disconnected/reconnected/session_closed
webui.externalFiles.onImport(handler) -> Promise<handle>                // Receive files from drops, pastes, or selections

webui.window.close({ reason? }) -> Promise<{ closed: true }>            // Close the window containing this page

webui.resource.url(ref) -> Promise<{ url, expiresAtUnix }>              // Reference → displayable URL
webui.resource.arrayBuffer(ref) -> Promise<ArrayBuffer>                 // Reference → bytes
webui.resource.info(resourceId) / upload(bytes, { mime }) -> Promise<result>

webui.interaction.transform.begin(options) -> Promise<interaction handle> // Start a property transform
webui.interaction.transform.drag(pointerEvent, options) -> drag handle   // Bind pointer dragging to a property transform
webui.interaction.transform.isSuppressed(targetId, propertyPath) -> boolean
```

## Resource IO convenience layer (`webui.resourceIO.*`; requires `nexus-resource-io.js`)

The following block uses signature notation, not executable JavaScript. See the topic guides for runnable examples.

All of these methods return a Promise; call them with `await`.

```text
resourceIO.onImport(handler) / onFiles / onImages / onText            // handler(event, meta); subscriptionId is null for picker results
resourceIO.pickFiles({ accept }) / pickImages                          // Open the picker; cancellation resolves null
resourceIO.importDirectory()                                           // Import a directory; cancellation resolves null
resourceIO.pickSaveDirectory()                                         // Choose a save directory
resourceIO.saveFile(bytes, { name, mime }) / saveFiles / saveText / saveJSON / saveCanvas(canvas)
resourceIO.callActionWithResource(name, { resource, params? })
resourceIO.registerAdapter({ id, canHandle(ctx), import(ctx), priority?, export? , dispose? })
   // Requires nexus-resource-dom.js to be loaded as well; otherwise reports unsupported_feature
```

## Zero-code attributes (requires the `io` + `dom` + `kit` scripts)

| Attribute | Purpose |
|---|---|
| data-nexus-import="images\|files" | Drop or paste into the target container |
| data-nexus-import-mode="append" | Append mode |
| data-nexus-pick / data-nexus-accept / data-nexus-target | Button opens the picker |
| data-nexus-save / data-nexus-source / data-nexus-name | Button saves |

## Window hit-test markers (transparent windows)

`data-nexus-window` (hit shape), `data-nexus-hit="rounded|circle|…"`, `data-nexus-drag` (drag handle), `data-nexus-no-drag` (exclude), and `data-nexus-selectable` (text selectable).

## Script file list and load order

Copy these from the framework copy's `nexus_web/websdk/` into the page directory, then reference them with relative paths:

| File | Purpose | Order constraint |
|---|---|---|
| nexus-resource-io.js | Resource IO core layer | Must load before kit |
| nexus-resource-dom.js | Zero-code attributes and adapter layer | Must load before kit |
| nexus-resource-kit.js | Automatic mounting entry point | Load last |
| nexus-file-input-takeover.js | Makes `<input type="file">` work directly | Independent |
| nexus-download-takeover.js | Makes `<a download>` work directly | Independent |
| nexus-resource-adapter-fabric.js | fabric.js adapter reference implementation | Independent |
| nexus-webui-vue.js / -react.js / -svelte.js | Adapter layer for each frontend framework | Independent |
| *.d.ts | Type definitions (development reference; do not load into the page) | — |

The two takeover scripts are enabled by default after loading. Temporarily switch them with `NexusFileInputTakeover.disable()/enable()` and `NexusDownloadTakeover.disable()/enable()`.

<!-- BEGIN GENERATED API -->
## Complete page SDK definitions (auto-generated)

This content comes directly from the project's public TypeScript type files and preserves the complete interface definitions and semantic comments. It includes the main SDK, Resource IO, resource kit, transform interaction, and frontend adapters. This is the exact inventory for the framework version used by this Skill; do not edit it manually.

### `nexus-webui.d.ts`

```ts
/*
 * TypeScript declarations for the Nexus UI Web page SDK.
 *
 * The SDK itself is injected by the host into every local plugin page; this
 * file only describes it. Copy it next to your page sources (or add it to
 * `types` in tsconfig) to get editor completion and type checking for
 * `window.acquireNexusWebUI()` and the optional framework adapters.
 *
 * Resource IO's types live in the sibling nexus-resource-io.d.ts (split out
 * to stay under the file-length budget, mirroring the nexus-resource-kit.js
 * / nexus-resource-io.js split); copy both files together -- everything is
 * re-exported below.
 */

import type { NexusResourceIO, WebUICancelledOutcome, WebUIDestinationRef, WebUIExternalFilesAPI, WebUIExternalFilesImportEvent, WebUIImportReceiptRecord, WebUIPickFilesOptions, WebUIResourceOperationEnvelope, WebUISaveCommitItem, WebUISaveCommitOutcome, WebUISaveTargetOptions } from './nexus-resource-io';
export * from './nexus-resource-io';

export type WebUIJSONValue =
  | null
  | boolean
  | number
  | string
  | WebUIJSONValue[]
  | { [key: string]: WebUIJSONValue };

/** Wire error surfaced by every rejected SDK promise. */
export interface WebUIError extends Error {
  name: 'WebUIError';
  /** Stable wire error code, e.g. 'permission_denied', 'resync_required'. */
  code: string;
  retryable?: boolean;
  debugId?: string;
}

export interface WebUIRequestOptions {
  /** Wait for an individual request response in milliseconds. Default 5000. */
  timeoutMs?: number;
  /** Extra automatic retries for pure reads (get/describe). 0-3, default 2. */
  retryAttempts?: number;
}

/** Sort by a field ascending, or provide an explicit field/direction pair. */
export type WebUIStateSortEntry =
  | string
  | { field: string; direction: 'asc' | 'desc' };

export interface WebUIStateQuery {
  fields?: readonly string[];
  filter?: Record<string, WebUIJSONValue>;
  sort?: readonly WebUIStateSortEntry[];
  limit?: number;
  cursor?: string | null;
  /** Detail states: single target id, e.g. 'obj:1024'. */
  id?: string;
  /** Detail states: batch lookup. */
  ids?: readonly string[];
  sceneId?: string;
  viewLayerId?: string;
  [extra: string]: WebUIJSONValue | readonly WebUIStateSortEntry[] | undefined;
}

export interface WebUIListSnapshot<TItem = Record<string, WebUIJSONValue>> {
  snapshotRevision: number;
  items: TItem[];
  ids?: string[];
  truncated?: boolean;
  nextCursor?: string | null;
  [extra: string]: WebUIJSONValue | TItem[] | undefined;
}

export interface WebUIItemSnapshot<TItem = Record<string, WebUIJSONValue>> {
  snapshotRevision: number;
  item: TItem | null;
  [extra: string]: WebUIJSONValue | TItem | undefined;
}

export type WebUISnapshot = WebUIListSnapshot | WebUIItemSnapshot;

/** Result envelope from state.get; stateRef is an opaque guard for blender.* states. */
export interface WebUIStateGetResult {
  canonicalKey: string;
  snapshot: WebUISnapshot;
  stateRef?: string;
}

export interface WebUISubscriptionMeta {
  canonicalKey: string | null;
  subscriptionId: string | null;
  /** Present when the subscription died with an error frame. */
  error?: WebUIError;
}

export type WebUIStateCallback<TSnapshot = WebUISnapshot> = (
  snapshot: TSnapshot | null,
  meta: WebUISubscriptionMeta,
) => void;

export interface WebUIReleaseResult {
  released: boolean;
}

export interface WebUIReleasable {
  release(options?: WebUIRequestOptions): Promise<{ unsubscribed: boolean }>;
  unsubscribe(options?: WebUIRequestOptions): Promise<{ unsubscribed: boolean }>;
}

export interface WebUISubscriptionHandle<TSnapshot = WebUISnapshot> extends WebUIReleasable {
  readonly subscriptionId: string | null;
  readonly canonicalKey: string | null;
  getSnapshot(): TSnapshot | null;
}

export interface WebUIEventMeta {
  name: string;
  subscriptionId: string;
  /** True when the host dropped older events for this subscription. */
  dropped: boolean;
}

export type WebUIEventCallback = (payload: WebUIJSONValue, meta: WebUIEventMeta) => void;

export interface WebUIEventHandle extends WebUIReleasable {
  readonly subscriptionId: string | null;
  readonly name: string;
}

/* WebUIExternalFileSource/Point/Item/RejectedItem, WebUIExternalFilesImportEvent
 * /Callback, and WebUIExternalFilesAPI live in nexus-resource-io.d.ts (imported
 * above): pickFiles/importDirectory return that item shape inside an operation
 * envelope. */

export interface WebUILifecycleHandle {
  release(): WebUIReleaseResult;
  unsubscribe(): WebUIReleaseResult;
}

export interface WebUIWindowCloseOptions extends WebUIRequestOptions {
  reason?: string;
}

export interface WebUIWindowCloseResult {
  closed: true;
}

export interface WebUIWindowAPI {
  close(options?: WebUIWindowCloseOptions): Promise<WebUIWindowCloseResult>;
}

export type WebUILifecycleKind =
  | 'ready'
  | 'stale'
  | 'disconnected'
  | 'reconnected'
  | 'session_closed';

export interface WebUIReadyInfo {
  protocolVersion: number;
  wireRevision: number;
  connectionEpoch: number;
  features: string[];
  [extra: string]: WebUIJSONValue | string[] | undefined;
}

/* --------------------------------------------------------------- resource */

/* The eight low-level resource.* operation types (WebUICancelledOutcome,
 * WebUISaveCommitItem, WebUIImportReceiptRecord, ...) live in
 * nexus-resource-io.d.ts, imported above. */

export interface WebUIResourceRef {
  resourceId: string;
  kind: string;
  mime: string;
  byteLength: number;
  revision: number;
  [extra: string]: WebUIJSONValue;
}

export interface WebUIResourceInfoResult {
  resourceRef: WebUIResourceRef;
}

export interface WebUIResourceUrlResult {
  resourceRef: WebUIResourceRef;
  url: string;
  expiresAtUnix: number;
}

export interface WebUIResourceUrlOptions extends WebUIRequestOptions {
  /** Native video playback with byte-range reads. Trusted virtual-local pages only. */
  mode?: 'default' | 'media';
}

export interface WebUIResourceUploadOptions extends WebUIRequestOptions {
  mime?: string;
}

export interface WebUIResourceUploadResult {
  uploadUrl: string;
  resourceId: string;
  expiresAtUnix: number;
  byteLength: number;
  mime: string;
}

export type WebUIResourceUploadBody = Blob | ArrayBuffer | ArrayBufferView;

export interface WebUIActionWithResourceInput {
  resource: WebUIResourceUploadBody;
  mime?: string;
  params?: Record<string, WebUIJSONValue>;
}

export interface NexusResourceMeta {
  resourceId: string;
  kind: string;
  mime: string;
  byteLength: number;
  revision: number;
  width?: number;
  height?: number;
  channels?: number;
  format?: string;
  colorSpace?: string;
  publishSource?: string;
  originalSourceError?: string;
  canvasExportable?: boolean | null;
  transport?: 'blob' | 'data_url';
  [extra: string]: WebUIJSONValue | undefined;
}

export interface NexusResourceImageResult {
  image: HTMLImageElement;
  ref: WebUIResourceRef;
  meta: NexusResourceMeta;
}

export interface NexusResourceImageBitmapResult {
  bitmap: ImageBitmap;
  ref: WebUIResourceRef;
  meta: NexusResourceMeta;
}

export interface NexusResourceHDRBytesResult {
  buffer: ArrayBuffer;
  ref: WebUIResourceRef;
  meta: NexusResourceMeta;
}

export interface NexusResourceKitMethods {
  loadImage(resourceRef: WebUIResourceRef, options?: WebUIRequestOptions): Promise<NexusResourceImageResult>;
  loadImageBitmap(
    resourceRef: WebUIResourceRef,
    options?: WebUIRequestOptions,
  ): Promise<NexusResourceImageBitmapResult>;
  loadHDRBytes(resourceRef: WebUIResourceRef, options?: WebUIRequestOptions): Promise<NexusResourceHDRBytesResult>;
}

export interface NexusResourceKitModule {
  readonly NEXUS_RESOURCE_KIT_VERSION: string;
  readonly version: string;
  /** `resourceIO` is present only when nexus-resource-io.js was also loaded before this file. */
  attach<TWebUI extends NexusWebUI>(webui: TWebUI): TWebUI & { resource: TWebUI['resource'] & NexusResourceKitMethods; resourceIO?: NexusResourceIO };
  createResourceKit(webui: NexusWebUI): NexusResourceKitMethods;
}

/* The resourceIO convenience layer's types (NexusImportEvent, NexusResourceIO,
 * the adapter protocol, ...) live in nexus-resource-io.d.ts, re-exported above. */

/* ------------------------------------------------------------------ store */

export interface WebUIStoreError {
  code: string;
  message: string;
}

interface WebUIStoreSnapshotBase {
  /** State key this store was created for. */
  key: string;
  /** True until the first real host snapshot (or error) arrives. */
  loading: boolean;
  error: WebUIStoreError | null;
  snapshotRevision: number;
}

export interface WebUIListStoreSnapshot<TItem = Record<string, WebUIJSONValue>>
  extends WebUIStoreSnapshotBase {
  items: TItem[];
  ids: string[];
  entities: Record<string, TItem>;
  truncated: boolean;
  nextCursor: string | null;
}

export interface WebUIItemStoreSnapshot<TItem = Record<string, WebUIJSONValue>>
  extends WebUIStoreSnapshotBase {
  item: TItem | null;
}

export type WebUIStoreSnapshot<TItem = Record<string, WebUIJSONValue>> =
  | WebUIListStoreSnapshot<TItem>
  | WebUIItemStoreSnapshot<TItem>;

export interface WebUIStoreOptions extends WebUIRequestOptions {
  /**
   * Snapshot shape of the underlying state: 'list' (default) yields
   * items/ids snapshots, 'item' yields a single-item snapshot.
   */
  shape?: 'list' | 'item';
}

export type WebUIStoreListener<TSnapshot> = (
  snapshot: TSnapshot,
  meta: { key: string; canonicalKey: string | null; subscriptionId: string | null },
) => void;

export type WebUIStoreMeta = { key: string; canonicalKey: string | null; subscriptionId: string | null };

export type WebUIStoreSelector<TSnapshot, TSelected> = (snapshot: TSnapshot) => TSelected;

export type WebUIStoreSelectorListener<TSelected> = (
  selected: TSelected,
  previous: TSelected | undefined,
  meta: WebUIStoreMeta,
) => void;

export type WebUIStoreEquality<TSelected> = (previous: TSelected, next: TSelected) => boolean;

/** Function returned by store.subscribe; call it to remove the listener. */
export interface WebUIStoreUnsubscriber {
  (): WebUIReleaseResult;
  unsubscribe(): WebUIReleaseResult;
  release(): WebUIReleaseResult;
}

export interface WebUIStateStore<TSnapshot extends WebUIStoreSnapshotBase = WebUIStoreSnapshot> {
  readonly key: string;
  readonly shape: 'list' | 'item';
  readonly disposed: boolean;
  /**
   * Current snapshot, synchronously. Reference-stable: equivalent content
   * keeps the exact same object, so shallow compares can bail out.
   */
  getSnapshot(): TSnapshot;
  /** Calls listener immediately with the current snapshot, then on changes. */
  subscribe(listener: WebUIStoreListener<TSnapshot>): WebUIStoreUnsubscriber;
  /** Calls listener immediately, then only when selected value or store meta changes. */
  select<TSelected>(
    selector: WebUIStoreSelector<TSnapshot, TSelected>,
    listener: WebUIStoreSelectorListener<TSelected>,
    equalityFn?: WebUIStoreEquality<TSelected>,
  ): WebUIStoreUnsubscriber;
  dispose(): void;
}

/* ---------------------------------------------------------- interaction */

/** 'rotation' writes the active rotationMode as 3 radians (Euler order, or XYZ for QUATERNION/AXIS_ANGLE); 'rotation_euler' writes rotation_euler directly. */
export type WebUITransformPropertyPath = 'location' | 'rotation' | 'rotation_euler' | 'scale';

export type WebUIVector3 = readonly [number, number, number];

export interface WebUITransformTarget {
  targetId: string;
  propertyPath: WebUITransformPropertyPath;
}

export interface WebUITransformUpdate extends WebUITransformTarget {
  value: WebUIVector3;
}

export interface WebUITransformBeginOptions extends WebUIRequestOptions {
  interactionId?: string;
  targets: readonly WebUITransformTarget[];
  requestOptions?: WebUIRequestOptions;
}

export interface WebUITransformCommitResult {
  interactionId: string;
  action: 'commit';
  targetCount: number;
  previewErrors: number;
  writeErrors: number;
  undoPushed: boolean;
  lastPreviewErrorCode?: string;
  lastWriteErrorCode?: string;
  undoErrorCode?: string;
  [extra: string]: WebUIJSONValue | undefined;
}

export interface WebUITransformCancelResult {
  interactionId: string;
  action: 'cancel';
  targetCount?: number;
  previewErrors?: number;
  writeErrors?: number;
  cancelled?: boolean;
  lastPreviewErrorCode?: string;
  lastWriteErrorCode?: string;
  [extra: string]: WebUIJSONValue | undefined;
}

export interface WebUITransformInteraction {
  readonly interactionId: string;
  readonly targets: readonly WebUITransformTarget[];
  readonly beginResult: Record<string, WebUIJSONValue> | null;
  readonly active: boolean;
  /** Accumulates changed target/property values; each send includes every pair updated in this operation. */
  update(updates: readonly WebUITransformUpdate[]): boolean;
  /** Requires all begin targets, using the accumulated preview when updates is omitted. */
  commit(
    updates?: readonly WebUITransformUpdate[],
    options?: WebUIRequestOptions,
  ): Promise<WebUITransformCommitResult>;
  cancel(options?: WebUIRequestOptions): Promise<WebUITransformCancelResult>;
  dispose(): void;
  isSuppressed(targetId: string, propertyPath: WebUITransformPropertyPath): boolean;
}

export interface WebUITransformDragContext {
  phase: 'start' | 'move' | 'end';
  interactionId: string;
  targets: readonly WebUITransformTarget[];
  startEvent: PointerEvent;
}

export interface WebUITransformPreviewMeta {
  phase: 'start' | 'move' | 'end';
  interactionId: string;
  coalescedEvents: readonly PointerEvent[];
}

export interface WebUITransformDragOptions {
  interactionId?: string;
  element?: EventTarget & {
    addEventListener(type: string, listener: EventListenerOrEventListenerObject, options?: boolean | AddEventListenerOptions): void;
    removeEventListener(type: string, listener: EventListenerOrEventListenerObject, options?: boolean | EventListenerOptions): void;
    setPointerCapture?(pointerId: number): void;
    releasePointerCapture?(pointerId: number): void;
  };
  targets: readonly WebUITransformTarget[];
  requestOptions?: WebUIRequestOptions;
  beginOptions?: WebUIRequestOptions;
  commitOptions?: WebUIRequestOptions;
  cancelOptions?: WebUIRequestOptions;
  updates(event: PointerEvent, context: WebUITransformDragContext): readonly WebUITransformUpdate[] | WebUIVector3;
  onPreview?(updates: readonly WebUITransformUpdate[], meta: WebUITransformPreviewMeta): void;
  onCommit?(result: WebUITransformCommitResult, meta: { interactionId: string }): void;
  onCancel?(result: WebUITransformCancelResult, meta: { phase: string; interactionId: string }): void;
  onError?(error: WebUIError, meta: { phase: string; interactionId: string }): void;
}

export interface WebUITransformDragGesture {
  readonly interactionId: string;
  readonly active: boolean;
  readonly ready: Promise<WebUITransformInteraction>;
  cancel(): void;
}

export interface WebUITransformAPI {
  begin(options: WebUITransformBeginOptions): Promise<WebUITransformInteraction>;
  drag(pointerEvent: PointerEvent, options: WebUITransformDragOptions): WebUITransformDragGesture;
  isSuppressed(targetId: string, propertyPath: WebUITransformPropertyPath): boolean;
}

/* -------------------------------------------------------------- main API */

export interface NexusWebUI {
  /** Host-confirmed handshake; resolves with the negotiated feature set. */
  ready(): Promise<WebUIReadyInfo>;
  dispose(): void;
  action: {
    call(
      name: string,
      payload?: WebUIJSONValue,
      options?: WebUIRequestOptions,
    ): Promise<WebUIJSONValue>;
    callWithResource(
      name: string,
      input: WebUIActionWithResourceInput,
      options?: WebUIRequestOptions,
    ): Promise<WebUIJSONValue>;
  };
  state: {
    get(
      key: string,
      query?: WebUIStateQuery | null,
      options?: WebUIRequestOptions,
    ): Promise<WebUIStateGetResult>;
    subscribe<TSnapshot = WebUISnapshot>(
      key: string,
      query: WebUIStateQuery | null | undefined,
      handler: WebUIStateCallback<TSnapshot>,
      options?: WebUIRequestOptions,
    ): Promise<WebUISubscriptionHandle<TSnapshot>>;
    unsubscribe(
      target: WebUISubscriptionHandle | string,
      options?: WebUIRequestOptions,
    ): Promise<{ unsubscribed: boolean }>;
    describe(
      key?: string | null,
      options?: WebUIRequestOptions,
    ): Promise<Record<string, WebUIJSONValue>>;
    store<TItem = Record<string, WebUIJSONValue>>(
      key: string,
      query?: WebUIStateQuery | null,
      options?: WebUIStoreOptions & { shape?: 'list' },
    ): WebUIStateStore<WebUIListStoreSnapshot<TItem>>;
    store<TItem = Record<string, WebUIJSONValue>>(
      key: string,
      query: WebUIStateQuery | null | undefined,
      options: WebUIStoreOptions & { shape: 'item' },
    ): WebUIStateStore<WebUIItemStoreSnapshot<TItem>>;
  };
  lifecycle: {
    on(kind: WebUILifecycleKind, handler: (payload: Record<string, WebUIJSONValue>) => void): WebUILifecycleHandle;
  };
  event: {
    on(name: string, handler: WebUIEventCallback, options?: WebUIRequestOptions): Promise<WebUIEventHandle>;
  };
  externalFiles: WebUIExternalFilesAPI;
  window: WebUIWindowAPI;
  resource: {
    info(resourceId: string, options?: WebUIRequestOptions): Promise<WebUIResourceInfoResult>;
    upload(resource: WebUIResourceUploadBody, options?: WebUIResourceUploadOptions): Promise<WebUIResourceUploadResult>;
    url(resourceRef: WebUIResourceRef, options?: WebUIResourceUrlOptions): Promise<WebUIResourceUrlResult>;
    arrayBuffer(resourceRef: WebUIResourceRef, options?: WebUIRequestOptions): Promise<ArrayBuffer>;
    // The first six low-level Resource IO operations resolve an operation
    // envelope. Its result uses the shared item/outcome shapes declared in
    // nexus-resource-io.d.ts; save operations never return a real path.
    // timeoutMs covers the start response only. The completion event, native
    // dialog and save work have no operation timeout. A timeout leaves the
    // outcome unknown, including whether a save already wrote files.
    pickFiles(options?: WebUIPickFilesOptions): Promise<WebUIResourceOperationEnvelope<WebUICancelledOutcome | WebUIExternalFilesImportEvent>>;
    importDirectory(options?: { initialPath?: string } & WebUIRequestOptions): Promise<WebUIResourceOperationEnvelope<WebUICancelledOutcome | WebUIExternalFilesImportEvent>>;
    pickSaveTarget(options?: WebUISaveTargetOptions): Promise<WebUIResourceOperationEnvelope<WebUICancelledOutcome | { destinationRef: WebUIDestinationRef }>>;
    pickSaveDirectory(options?: { initialPath?: string } & WebUIRequestOptions): Promise<WebUIResourceOperationEnvelope<WebUICancelledOutcome | { destinationRef: WebUIDestinationRef }>>;
    commitSaveResource(item: WebUISaveCommitItem, options?: WebUIRequestOptions): Promise<WebUIResourceOperationEnvelope<WebUISaveCommitOutcome>>;
    commitSaveResources(request: { items: readonly WebUISaveCommitItem[] }, options?: WebUIRequestOptions): Promise<WebUIResourceOperationEnvelope<WebUISaveCommitOutcome[]>>;
    /** A successful response resolves {cancelled: true} and rejects the still-pending operation with code 'cancelled'. */
    cancelOperation(operationId: string, options?: WebUIRequestOptions): Promise<{ cancelled: boolean }>;
    reportImport(records: readonly WebUIImportReceiptRecord[], options?: WebUIRequestOptions): Promise<{ recorded: boolean }>;
  } & Partial<NexusResourceKitMethods>;
  interaction: {
    transform: WebUITransformAPI;
    schedule?(): void;
    dispose?(): void;
  };
}

declare global {
  interface Window {
    acquireNexusWebUI(): NexusWebUI;
    whenNexusWebUIReady(): Promise<WebUIReadyInfo>;
  }
}

/* --------------------------------------------------- framework adapters */

/** React 18+ subset consumed by the React adapter. */
export interface ReactLikeForWebUI {
  useSyncExternalStore<T>(subscribe: (onStoreChange: () => void) => () => void, getSnapshot: () => T): T;
  useRef<T>(initial: T | null): { current: T | null };
  useCallback<T extends (...args: never[]) => unknown>(callback: T, deps: readonly unknown[]): T;
}

export interface NexusWebUIReactHooks {
  useWebUIState<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query?: WebUIStateQuery | null,
    options?: WebUIStoreOptions & { shape?: 'list' },
  ): WebUIListStoreSnapshot<TItem>;
  useWebUIState<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query: WebUIStateQuery | null | undefined,
    options: WebUIStoreOptions & { shape: 'item' },
  ): WebUIItemStoreSnapshot<TItem>;
}

export interface NexusWebUIReactModule {
  createWebUIHooks(react: ReactLikeForWebUI, webui?: NexusWebUI): NexusWebUIReactHooks;
}

/** Vue 3 subset consumed by the Vue adapter. */
export interface VueLikeForWebUI {
  shallowRef<T>(value: T): { value: T };
  getCurrentScope?(): unknown;
  onScopeDispose?(fn: () => void): void;
}

export interface NexusWebUIVueState<TSnapshot extends WebUIStoreSnapshotBase = WebUIStoreSnapshot> {
  snapshot: { value: TSnapshot };
  store: WebUIStateStore<TSnapshot>;
  dispose(): void;
}

export interface NexusWebUIVueComposables {
  useWebUIState<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query?: WebUIStateQuery | null,
    options?: WebUIStoreOptions & { shape?: 'list' },
  ): NexusWebUIVueState<WebUIListStoreSnapshot<TItem>>;
  useWebUIState<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query: WebUIStateQuery | null | undefined,
    options: WebUIStoreOptions & { shape: 'item' },
  ): NexusWebUIVueState<WebUIItemStoreSnapshot<TItem>>;
}

export interface NexusWebUIVueModule {
  createWebUIComposables(vue: VueLikeForWebUI, webui?: NexusWebUI): NexusWebUIVueComposables;
}

/** Svelte-store-contract wrapper returned by the Svelte adapter. */
export interface NexusWebUISvelteStore<TSnapshot extends WebUIStoreSnapshotBase = WebUIStoreSnapshot> {
  subscribe(run: (snapshot: TSnapshot) => void): () => void;
  getSnapshot(): TSnapshot;
  dispose(): void;
}

export interface NexusWebUISvelteStores {
  stateStore<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query?: WebUIStateQuery | null,
    options?: WebUIStoreOptions & { shape?: 'list' },
  ): NexusWebUISvelteStore<WebUIListStoreSnapshot<TItem>>;
  stateStore<TItem = Record<string, WebUIJSONValue>>(
    key: string,
    query: WebUIStateQuery | null | undefined,
    options: WebUIStoreOptions & { shape: 'item' },
  ): NexusWebUISvelteStore<WebUIItemStoreSnapshot<TItem>>;
}

export interface NexusWebUISvelteModule {
  createWebUIStores(webui?: NexusWebUI): NexusWebUISvelteStores;
}

declare global {
  // Each global below is defined only when its matching sibling <script> was loaded.
  const NEXUS_RESOURCE_KIT_VERSION: string;
  const NexusWebUIReact: NexusWebUIReactModule;
  const NexusWebUIVue: NexusWebUIVueModule;
  const NexusWebUISvelte: NexusWebUISvelteModule;
  const NexusResourceKit: NexusResourceKitModule;
}
```

### `nexus-resource-io.d.ts`

```ts
/*
 * TypeScript declarations for the Resource IO web SDK layer.
 *
 * Split out of nexus-webui.d.ts purely to keep that file under the
 * maintainability file-length budget -- mirrors how
 * runtime/webui/resource/io_protocol.py was split out of protocol.py on the
 * Python side for the same reason. This file describes:
 * - The eight low-level resource.* operation types (pickFiles,
 *   importDirectory, pickSaveTarget, pickSaveDirectory, commitSaveResource,
 *   commitSaveResources, cancelOperation, reportImport) referenced by
 *   NexusWebUI['resource'] in nexus-webui.d.ts.
 * - The resourceIO convenience layer (nexus-resource-io.js /
 *   nexus-resource-dom.js): NexusImportEvent, NexusResourceIO, the adapter
 *   protocol, and the two module factories.
 * - The shared enable/disable contract exposed by the standard file-input and
 *   download takeover scripts.
 *
 * nexus-webui.d.ts re-exports everything here (`export * from
 * './nexus-resource-io'`), so consumers can keep importing resourceIO types
 * from either file; copy both files next to your page sources together.
 */

import type {
  NexusResourceMeta,
  WebUIActionWithResourceInput,
  WebUIEventHandle,
  WebUIEventMeta,
  WebUIJSONValue,
  WebUIRequestOptions,
  WebUIResourceRef,
  WebUIResourceUploadBody,
  NexusWebUI,
} from './nexus-webui';

/* ------------------------------------------------------------ external files */

/**
 * externalFiles.onImport emits 'drop' plus either the legacy 'paste' source or
 * Resource IO's precise 'paste_files' / 'paste_image' sources. 'pick_files' /
 * 'import_directory' come from the matching resource.* operations below.
 */
export type WebUIExternalFileSource =
  | 'drop'
  | 'paste'
  | 'paste_files'
  | 'paste_image'
  | 'pick_files'
  | 'import_directory';

export interface WebUIExternalFilePoint {
  x: number;
  y: number;
}

export interface WebUIExternalFileItem {
  itemId: string;
  name: string;
  mime: string;
  byteLength: number;
  width?: number | null;
  height?: number | null;
  resourceRef: WebUIResourceRef;
}

export interface WebUIExternalFileRejectedItem {
  name: string;
  code: string;
  message: string;
}

export interface WebUIExternalFilesImportEvent {
  importId: string;
  source: WebUIExternalFileSource;
  clientPoint: WebUIExternalFilePoint | null;
  files: WebUIExternalFileItem[];
  rejected: WebUIExternalFileRejectedItem[];
}

export type WebUIExternalFilesImportCallback = (
  event: WebUIExternalFilesImportEvent,
  meta: WebUIEventMeta,
) => void;

export interface WebUIExternalFilesAPI {
  onImport(handler: WebUIExternalFilesImportCallback, options?: WebUIRequestOptions): Promise<WebUIEventHandle>;
}

/** Public enable/disable control exposed by each standard Web takeover script. */
export interface NexusTakeoverModule {
  readonly version: string;
  enable(): void;
  disable(): void;
}

/* ------------------------------------------------- low-level resource IO */

/** Completion envelope returned by the six asynchronous pick/save operations. */
export interface WebUIResourceOperationEnvelope<TResult> {
  operationId: string;
  result: TResult;
}

/**
 * Every pick/save-target operation's envelope contains this result when the
 * user dismisses the native dialog -- cancel is a normal outcome, not an
 * error. commitSaveResource(s) never produces this result.
 */
export interface WebUICancelledOutcome {
  cancelled: true;
}

export interface WebUIResourceIORequestOptions extends WebUIRequestOptions {
  /** Native file dialog filter, e.g. "*.png;*.jpg". Display-only: never a security boundary. */
  filterGlob?: string;
  initialPath?: string;
}

export interface WebUIPickFilesOptions extends WebUIResourceIORequestOptions {
  /** True (default) opens the multi-file dialog; false opens a single-file dialog. */
  multiple?: boolean;
}

export interface WebUISaveTargetOptions extends WebUIResourceIORequestOptions {
  suggestedName?: string;
}

export interface WebUIDestinationRef {
  destinationId: string;
  kind: 'file' | 'directory';
  /** Selected basename when the file existed at picker completion and the window allows confirming replacement. */
  existingFileName?: string;
}

/**
 * "confirm" and "error" currently behave identically (both fail with code
 * "name_conflict" on a clash) at commit time, independently of the file picker.
 * Retry with "overwrite" or "rename" to proceed past a conflict.
 */
export type WebUISaveConflictPolicy = 'confirm' | 'overwrite' | 'rename' | 'error';

export interface WebUISaveCommitItem {
  destinationId: string;
  resourceId: string;
  suggestedName?: string;
  onConflict?: WebUISaveConflictPolicy;
}

export interface WebUISaveCommitOutcome {
  ok: boolean;
  code: string | null;
  fileName: string | null;
  byteLength: number | null;
  message: string;
}

export type WebUIImportReceiptKind = 'resource_loaded' | 'failed' | 'released';

export interface WebUIImportReceiptRecord {
  importId: string;
  traceId: string;
  receipt: WebUIImportReceiptKind;
  itemIds: readonly string[];
  ok: boolean;
  message?: string | null;
  error?: string | null;
}

/* --------------------------------------------------------- resource IO kit */

export interface NexusImportPoint {
  x: number;
  y: number;
}

/** Why `placement.fallbackPoint` differs from `placement.clientPoint`; null means it did not. */
export type NexusPlacementFallbackReason = 'missing' | 'invalid' | 'out_of_bounds' | null;

export interface NexusImportPlacement {
  coordinateSpace: 'css';
  clientPoint: NexusImportPoint | null;
  viewportCenter: NexusImportPoint;
  /** Always usable: clientPoint when valid and in-bounds, otherwise viewportCenter. */
  fallbackPoint: NexusImportPoint;
  fallbackReason: NexusPlacementFallbackReason;
}

export interface NexusImportedImage {
  item: WebUIExternalFileItem;
  image: HTMLImageElement;
  ref: WebUIResourceRef;
  meta: NexusResourceMeta;
}

export interface NexusImportedText {
  item: WebUIExternalFileItem;
  text: string;
  ref: WebUIResourceRef;
}

/**
 * Metadata only -- bytes are not eagerly fetched or acknowledged as loaded.
 * Call webui.resource.arrayBuffer(ref) during the 600-second import lease and
 * retain the returned ArrayBuffer for longer use; report `released` for early cleanup.
 */
export interface NexusImportedBinary {
  item: WebUIExternalFileItem;
  ref: WebUIResourceRef;
}

export interface NexusImportEvent {
  importId: string | null;
  /** Derived by the kit (defaults to importId); the host never sends one. */
  traceId: string;
  source: WebUIExternalFileSource;
  /** Shorthand for placement.fallbackPoint. */
  point: NexusImportPoint;
  placement: NexusImportPlacement;
  /** Raw wire items, unclassified. */
  files: WebUIExternalFileItem[];
  /** Successfully decoded images in their relative order from files. */
  images: NexusImportedImage[];
  /** Successfully decoded text in its relative order from files. */
  texts: NexusImportedText[];
  binaries: NexusImportedBinary[];
  rejected: WebUIExternalFileRejectedItem[];
  /** Nearest ancestor with [data-nexus-import] (or a bare <canvas>) at `point`; computed by the kit, never sent by the host. */
  targetElement: Element | null;
  /** The untouched (already-sanitized) wire payload this event was built from. */
  raw: WebUIJSONValue;
}

/** A completed file or directory pick has no import event subscription. */
export type NexusImportEventMeta = WebUIEventMeta | {
  name: 'nexus.external_files.import';
  subscriptionId: null;
  dropped: false;
};

export type NexusImportEventCallback = (event: NexusImportEvent, meta: NexusImportEventMeta) => void;

export interface NexusResourceIOSubscriptionHandle {
  release(): Promise<{ unsubscribed: boolean }>;
  unsubscribe(): Promise<{ unsubscribed: boolean }>;
}

/** The request budget covers the start response. A native dialog can stay open longer. */
export interface NexusPickOptions extends WebUIRequestOptions {
  /** Extensions ("['.png']"), mime types ("image/png"), or "image/*"; narrows the native dialog filter only. */
  accept?: string | readonly string[];
  initialPath?: string;
}

export interface NexusPickFilesOptions extends NexusPickOptions {
  /** True (default) allows selecting multiple files; false opens a single-file dialog. */
  multiple?: boolean;
}

/**
 * timeoutMs applies separately to target selection, each upload-ticket
 * request and the commit start response. The dialog, upload body and
 * disk writes follow their own lifecycles. A timeout leaves the save
 * outcome unknown, including whether any files were written.
 */
export interface NexusSaveOptions extends WebUIRequestOptions {
  name?: string;
  mime?: string;
  accept?: string | readonly string[];
  initialPath?: string;
  onConflict?: WebUISaveConflictPolicy;
}

export interface NexusSaveFilesItem {
  bytes: WebUIResourceUploadBody;
  mime?: string;
  name?: string;
  onConflict?: WebUISaveConflictPolicy;
}

export interface NexusSaveResult {
  ok: boolean;
  /** True when the user dismissed the save-target dialog; the other fields are then all null/default. */
  cancelled: boolean;
  fileName: string | null;
  byteLength: number | null;
  code: string | null;
  message: string;
}

export interface NexusResourceAdapterContext {
  element: Element;
  importEvent: NexusImportEvent;
  point: NexusImportPoint;
  placement: NexusImportPlacement;
  webui: NexusWebUI;
  /** Converts a page CSS point (defaults to placement.fallbackPoint) into target-element-local coordinates. */
  localPoint(target?: Element): NexusImportPoint;
}

export interface NexusResourceAdapterExportContext {
  element: Element;
  webui: NexusWebUI;
}

/** Third-party/complex-component adapter protocol; see nexus-resource-adapter-*.js for an example. */
export interface NexusResourceAdapter {
  id: string;
  /** Higher runs first. Built-ins: canvas=10, DOM default=0. User adapters default to 50. */
  priority?: number;
  canHandle(ctx: NexusResourceAdapterContext): boolean;
  import(ctx: NexusResourceAdapterContext): void | Promise<void>;
  export?(ctx: NexusResourceAdapterExportContext): Promise<{ blob: Blob; mime: string; suggestedName?: string }>;
  dispose?(): void;
}

export interface NexusResourceAdapterHandle {
  unregister(): void;
}

export interface NexusFabricObjectLike {
  set(options: Record<string, string | number>): void;
}

export interface NexusFabricPromiseImageFactoryLike {
  fromURL(url: string): Promise<NexusFabricObjectLike | null | undefined>;
}

export interface NexusFabricCallbackImageFactoryLike {
  fromURL(
    url: string,
    callback: (image: NexusFabricObjectLike | null | undefined) => void,
  ): void;
}

export interface NexusFabricCanvasLike {
  lowerCanvasEl?: HTMLCanvasElement;
  upperCanvasEl?: HTMLCanvasElement;
  wrapperEl?: Element;
  getZoom?(): number;
  add(object: object): void;
  requestRenderAll?(): void;
  getElement?(): HTMLCanvasElement;
}

export interface NexusFabricNamespaceLike {
  Image?: NexusFabricCallbackImageFactoryLike | NexusFabricPromiseImageFactoryLike;
  FabricImage?: NexusFabricPromiseImageFactoryLike;
  Textbox?: new (text: string, options: Record<string, string | number>) => object;
}

export interface NexusResourceAdapterFabricOptions {
  canvas: NexusFabricCanvasLike;
  fabric?: NexusFabricNamespaceLike;
  id?: string;
  priority?: number;
}

export interface NexusResourceAdapterFabricModule {
  readonly NEXUS_RESOURCE_ADAPTER_FABRIC_VERSION: string;
  readonly version: string;
  readonly ADAPTED_LIBRARY: 'fabric';
  readonly ADAPTED_LIBRARY_VERSION_RANGE: string;
  create(options: NexusResourceAdapterFabricOptions): NexusResourceAdapter;
}

export interface NexusEnableDOMOptions {
  /** Rebinds click delegation to this root instead of `document`. */
  root?: Document | Element;
  /** false tears down click delegation without rebinding (opt out of zero-code entirely). */
  enabled?: boolean;
}

export interface NexusResourceIO {
  onImport(handler: NexusImportEventCallback): Promise<NexusResourceIOSubscriptionHandle>;
  /** Fires only when the delivered event has at least one file. */
  onFiles(handler: NexusImportEventCallback): Promise<NexusResourceIOSubscriptionHandle>;
  /** Fires only when the delivered event has at least one image. */
  onImages(handler: NexusImportEventCallback): Promise<NexusResourceIOSubscriptionHandle>;
  /** Fires only when the delivered event has at least one text item. */
  onText(handler: NexusImportEventCallback): Promise<NexusResourceIOSubscriptionHandle>;
  /** Resolves null (not an error) when the user cancels the native dialog. */
  pickFiles(options?: NexusPickFilesOptions): Promise<NexusImportEvent | null>;
  pickImages(options?: NexusPickFilesOptions): Promise<NexusImportEvent | null>;
  importDirectory(options?: NexusPickOptions): Promise<NexusImportEvent | null>;
  pickSaveDirectory(options?: NexusPickOptions): Promise<WebUICancelledOutcome | { destinationRef: WebUIDestinationRef }>;
  saveFile(bytes: WebUIResourceUploadBody, options?: NexusSaveOptions): Promise<NexusSaveResult>;
  saveFiles(items: readonly NexusSaveFilesItem[], options?: NexusSaveOptions): Promise<NexusSaveResult[]>;
  saveText(text: string, options?: NexusSaveOptions): Promise<NexusSaveResult>;
  saveJSON(value: WebUIJSONValue, options?: NexusSaveOptions): Promise<NexusSaveResult>;
  saveCanvas(canvas: HTMLCanvasElement, options?: NexusSaveOptions): Promise<NexusSaveResult>;
  callActionWithResource(
    actionName: string,
    options: WebUIActionWithResourceInput & { requestOptions?: WebUIRequestOptions },
  ): Promise<WebUIJSONValue>;
  /** Rejects with 'unsupported_feature' without the DOM module, or 'cancelled' on a closed DOM instance. */
  registerAdapter(adapter: NexusResourceAdapter): Promise<NexusResourceAdapterHandle>;
  /** Rejects with code 'unsupported_feature' unless nexus-resource-dom.js was also loaded. */
  enableDOM(options?: NexusEnableDOMOptions): Promise<boolean>;
  dispose(): void;
}

export interface NexusResourceIOModule {
  readonly NEXUS_RESOURCE_IO_VERSION: string;
  readonly version: string;
  createResourceIO(webui: NexusWebUI): NexusResourceIO;
}

export interface NexusResourceDOMExtension {
  dispatch(ctx: { element: Element; event: NexusImportEvent; webui: NexusWebUI }): Promise<void>;
  disposeDom(): void;
  registerAdapter(adapter: NexusResourceAdapter): Promise<NexusResourceAdapterHandle>;
  enableDOM(options?: NexusEnableDOMOptions): Promise<boolean>;
}

export interface NexusResourceDOMModule {
  readonly NEXUS_RESOURCE_DOM_VERSION: string;
  readonly version: string;
  installInto(resourceIO: NexusResourceIO, ctx: Record<string, unknown>): NexusResourceDOMExtension;
}

declare global {
  // Each global below is defined only when its matching sibling <script> was loaded.
  const NEXUS_RESOURCE_IO_VERSION: string;
  const NEXUS_RESOURCE_DOM_VERSION: string;
  const NexusResourceIO: NexusResourceIOModule;
  const NexusResourceDOM: NexusResourceDOMModule;
  const NexusResourceAdapterFabric: NexusResourceAdapterFabricModule;
  const NEXUS_FILE_INPUT_TAKEOVER_VERSION: string;
  const NexusFileInputTakeover: NexusTakeoverModule;
  const NEXUS_DOWNLOAD_TAKEOVER_VERSION: string;
  const NexusDownloadTakeover: NexusTakeoverModule;
}
```
<!-- END GENERATED API -->
