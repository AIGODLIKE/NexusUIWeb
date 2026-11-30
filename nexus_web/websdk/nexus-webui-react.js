/*
 * Nexus UI Web React adapter.
 *
 * Thin comfort layer over the injected page SDK (window.acquireNexusWebUI()).
 * Copy this file into your plugin web root and load it with a same-origin
 * <script> tag; it registers the global `NexusWebUIReact`. In module builds it
 * is also require()-able (UMD). React itself is NOT bundled here: pass your
 * React 18+ namespace into the factory so this file stays framework-version
 * agnostic and works without a bundler.
 *
 *   const { useWebUIState } = NexusWebUIReact.createWebUIHooks(React);
 *   function Panel() {
 *     const objects = useWebUIState("blender.objects", { fields: ["id", "type"] });
 *     return objects.loading ? <p>加载中…</p> : <p>{objects.items.length}</p>;
 *   }
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.NexusWebUIReact = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var placeholderCache = {};

  // Pre-store placeholder returned while React renders before the subscribe
  // effect has created the store. Cached per key+shape so repeated getSnapshot
  // calls in one render pass return the same reference (useSyncExternalStore
  // treats a fresh object as a state change and would re-render forever).
  function placeholderSnapshot(key, shape) {
    var cacheKey = String(key || '') + '\u0000' + shape;
    if (!placeholderCache[cacheKey]) {
      var base = { key: String(key || ''), loading: true, error: null, snapshotRevision: 0 };
      if (shape === 'item') {
        base.item = null;
      } else {
        base.items = [];
        base.ids = [];
        base.entities = Object.create(null);
        base.truncated = false;
        base.nextCursor = null;
      }
      placeholderCache[cacheKey] = Object.freeze(base);
    }
    return placeholderCache[cacheKey];
  }

  function createWebUIHooks(React, webui) {
    if (!React || typeof React.useSyncExternalStore !== 'function') {
      throw new Error('createWebUIHooks requires React 18+ (useSyncExternalStore).');
    }

    function resolveBridge() {
      if (webui) { return webui; }
      if (typeof window !== 'undefined' && typeof window.acquireNexusWebUI === 'function') {
        return window.acquireNexusWebUI();
      }
      throw new Error('Nexus WebUI bridge is unavailable.');
    }

    function useWebUIState(key, query, options) {
      var shape = options && options.shape === 'item' ? 'item' : 'list';
      // Serialized identity: a new key/query/options combination re-subscribes,
      // an equivalent literal does not. Tutorial-level policy; hoist the query
      // object out of the component if you need to skip the stringify cost.
      var storeKey = String(key || '') + '\u0000' +
        JSON.stringify(query === undefined ? null : query) + '\u0000' +
        JSON.stringify(options === undefined ? null : options);
      var box = React.useRef(null);
      if (box.current === null) { box.current = { store: null }; }

      // The store is created inside subscribe (not render) so StrictMode's
      // mount/unmount/mount cycle always pairs one store with one dispose.
      var subscribe = React.useCallback(function (onStoreChange) {
        var store = resolveBridge().state.store(key, query, options);
        box.current.store = store;
        var stop = store.subscribe(function () { onStoreChange(); });
        return function () {
          stop();
          store.dispose();
          if (box.current.store === store) { box.current.store = null; }
        };
      }, [storeKey]); // eslint-disable-line react-hooks/exhaustive-deps

      var getSnapshot = React.useCallback(function () {
        var store = box.current.store;
        return store ? store.getSnapshot() : placeholderSnapshot(key, shape);
      }, [storeKey]); // eslint-disable-line react-hooks/exhaustive-deps

      return React.useSyncExternalStore(subscribe, getSnapshot);
    }

    return { useWebUIState: useWebUIState };
  }

  return { createWebUIHooks: createWebUIHooks };
}));
