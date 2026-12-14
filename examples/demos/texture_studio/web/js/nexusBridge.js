(function () {
    'use strict';

    const STATE_KEY = 'plugin.texture_studio.source';
    const MESH_STATE_KEY = 'plugin.texture_studio.mesh';
    const SAVE_ACTION = 'plugin.texture_studio.save';
    const PUBLISH_MESH_ACTION = 'plugin.texture_studio.mesh.publish';
    const SOURCE_FIELDS = [
        'id',
        'targetId',
        'name',
        'width',
        'height',
        'colorspace',
        'sourceNodeId',
        'nodeTreeId',
        'materialId',
        'status',
        'reason',
        'resourceRef',
        'byteLength',
        'hdrResourceRef',
        'hdrByteLength',
        'hdrName',
        'hdrSource'
    ];
    const MESH_FIELDS = [
        'id',
        'status',
        'reason',
        'objectName',
        'objectType',
        'resourceRef',
        'byteLength',
        'triangleCount',
        'loopCount',
        'vertexCount',
        'uvLayerName',
        'revision'
    ];

    let webuiRef = null;
    let sourceRequest = null;
    let appliedSourceRefKey = '';
    let hdrRequest = null;
    let meshRevision = -1;
    let meshRequest = null;
    let lastSourceGuard = null;

    function text(value, fallback) {
        return value === null || value === undefined || value === '' ? fallback : String(value);
    }

    function errorCode(error) {
        return error && error.code ? String(error.code) : text(error && error.message, 'unknown');
    }

    function t(key, values = {}, fallback = key) {
        return window.TextureStudioI18n.t(key, values, fallback);
    }

    function bridgeUnavailableError() {
        const error = new Error('Nexus WebUI bridge is unavailable.');
        error.code = 'bridge_unavailable';
        return error;
    }

    function reportBridge(message, level = 'info') {
        if (typeof Utils !== 'undefined' && typeof Utils.reportDiagnostic === 'function') {
            Utils.reportDiagnostic(t('diagnostic.resourceBridge', {}, 'Resource Bridge'), message, level);
        }
    }

    // INTENTIONAL_KEEP: Texture Studio owns additional long-wait bridge diagnostics.
    function waitForNexusWebUI(timeoutMs = 30000) {
        const startedAt = Date.now();
        let waitingReported = false;
        return new Promise((resolve, reject) => {
            function check() {
                const acquire = window.acquireNexusWebUI;
                const webui = typeof acquire === 'function' ? acquire() : null;
                if (webui) {
                    resolve(webui);
                    return;
                }
                if (Date.now() - startedAt >= timeoutMs) {
                    reject(bridgeUnavailableError());
                    return;
                }
                if (!waitingReported && Date.now() - startedAt >= 1000) {
                    waitingReported = true;
                    reportBridge(t('bridge.waitingInjection', {}, 'Waiting for Blender to inject the resource bridge.'));
                }
                window.setTimeout(check, 16);
            }
            check();
        });
    }

    function waitForApp(timeoutMs = 5000) {
        const startedAt = Date.now();
        return new Promise((resolve, reject) => {
            function check() {
                if (window.app && typeof window.app.handleImageElement === 'function') {
                    resolve(window.app);
                    return;
                }
                if (Date.now() - startedAt >= timeoutMs) {
                    reject(new Error('Texture Studio app is not ready.'));
                    return;
                }
                window.setTimeout(check, 16);
            }
            check();
        });
    }

    function resourceKey(ref) {
        if (!ref || typeof ref !== 'object') return '';
        const resourceId = text(ref.resourceId, '');
        return resourceId ? `${resourceId}:${text(ref.revision, '')}` : '';
    }

    function canUseSource(item) {
        return item && item.status === 'ready' && item.resourceRef && item.id;
    }

    function canUseMesh(item) {
        return item && item.status === 'ready' && item.resourceRef && item.id;
    }

    function isRendererUnavailable(app) {
        return Boolean(app && typeof app.isRendererUnavailable === 'function' && app.isRendererUnavailable());
    }

    function canGenerateMaps(app) {
        return Boolean(app && app.webglAvailable !== false && app.processor);
    }

    function normalizeItem(value) {
        return value && value.item ? value.item : value;
    }

    function updateSourceGuard(snapshot, meta) {
        lastSourceGuard = null;
        if (snapshot.loading || snapshot.error) return;
        const item = snapshot.item;
        const refKey = canUseSource(item) ? resourceKey(item.resourceRef) : '';
        const revision = Number(snapshot.snapshotRevision);
        const canonicalKey = meta && meta.canonicalKey ? String(meta.canonicalKey) : '';
        const subscriptionId = meta && meta.subscriptionId ? String(meta.subscriptionId) : '';
        if (!refKey || !item.sourceNodeId || !item.nodeTreeId || !canonicalKey || !subscriptionId || !Number.isInteger(revision) || revision <= 0) {
            return;
        }
        lastSourceGuard = {
            refKey,
            targetId: text(item.targetId, item.id),
            sourceNodeId: item.sourceNodeId,
            nodeTreeId: item.nodeTreeId,
            stateKey: STATE_KEY,
            canonicalKey,
            subscriptionId,
            snapshotRevision: revision
        };
    }

    function attachResourceKit(webui) {
        if (!window.NexusResourceKit || typeof window.NexusResourceKit.attach !== 'function') {
            const error = new Error('NexusResourceKit is unavailable.');
            error.code = 'resource_kit_unavailable';
            throw error;
        }
        return window.NexusResourceKit.attach(webui);
    }

    function renderSource(snapshot, meta) {
        updateSourceGuard(snapshot, meta);
        loadEnvironmentHdr(snapshot.error || snapshot.loading ? null : snapshot.item);
        if (snapshot.error || snapshot.loading || !canUseSource(snapshot.item)) {
            sourceRequest = null;
        }
        if (snapshot.error) {
            console.warn('Texture Studio source state failed:', errorCode(snapshot.error));
            reportBridge(t('bridge.stateFailed', { code: errorCode(snapshot.error) }, `State read failed: ${errorCode(snapshot.error)}`), 'error');
            return;
        }
        if (snapshot.loading || !snapshot.item) {
            reportBridge(t('bridge.waitingSource', {}, 'Waiting for the selected Blender image node.'));
            return;
        }
        const item = snapshot.item;
        if (!canUseSource(item)) {
            if (item && item.reason) {
                console.warn('Texture Studio source unavailable:', item.reason);
                reportBridge(t('bridge.noImageReason', { reason: item.reason }, `No usable image: ${item.reason}`), 'error');
            } else if (item && item.status) {
                reportBridge(t('bridge.imageStatus', { status: item.status }, `Image status unavailable: ${item.status}`), 'error');
            } else {
                reportBridge(t('bridge.noImage', {}, 'No usable image received.'), 'error');
            }
            return;
        }
        const refKey = resourceKey(item.resourceRef);
        if (!refKey || refKey === sourceRequest?.refKey) {
            return;
        }
        if (window.app && !canGenerateMaps(window.app)) {
            sourceRequest = null;
            reportBridge('');
            return;
        }
        const request = { refKey };
        sourceRequest = request;
        reportBridge(t('bridge.readingImage', { name: text(item.name, item.id), bytes: text(item.byteLength, '?') }, `Reading: ${text(item.name, item.id)}, ${text(item.byteLength, '?')} bytes`));
        waitForApp().then(async (app) => {
            if (sourceRequest !== request) return;
            if (!canGenerateMaps(app)) {
                sourceRequest = null;
                reportBridge('');
                return;
            }
            const result = await webuiRef.resource.loadImage(item.resourceRef);
            if (sourceRequest !== request) return;
            appliedSourceRefKey = '';
            const applied = await app.handleImageElement(result.image, text(item.name, item.id));
            if (sourceRequest !== request) return;
            if (applied) {
                appliedSourceRefKey = refKey;
                reportBridge('');
            } else {
                sourceRequest = null;
            }
        }).catch((error) => {
            if (sourceRequest !== request) return;
            sourceRequest = null;
            console.warn('Texture Studio source load failed:', errorCode(error));
            reportBridge(t('bridge.imageReadFailed', { code: errorCode(error) }, `Read or import failed: ${errorCode(error)}`), 'error');
        });
    }

    function loadEnvironmentHdr(item) {
        if (isRendererUnavailable(window.app)) {
            hdrRequest = null;
            return;
        }
        const refKey = resourceKey(item?.hdrResourceRef);
        if (!refKey) {
            if (!hdrRequest?.applied) hdrRequest = null;
            return;
        }
        if (refKey === hdrRequest?.refKey) {
            return;
        }
        const request = { refKey, applied: false };
        hdrRequest = request;
        const isCurrent = () => hdrRequest === request;
        const isBlenderWorld = item.hdrSource === 'blender_world';
        const hdrKind = isBlenderWorld ? t('bridge.blenderHdr', {}, 'Blender HDR') : t('bridge.defaultHdr', {}, 'default HDR');
        const hdrLabel = text(item.hdrName, isBlenderWorld ? 'Blender World HDR' : 'studio_small_09_1k.hdr');
        waitForApp().then(async (app) => {
            if (!isCurrent()) return;
            if (isRendererUnavailable(app)) {
                hdrRequest = null;
                return;
            }
            if (window.TextureStudioDiagnostics && typeof window.TextureStudioDiagnostics.report === 'function') {
                window.TextureStudioDiagnostics.report('HDR', t('bridge.readingHdr', { kind: hdrKind, label: hdrLabel, bytes: text(item.hdrByteLength, '?') }, `Reading ${hdrKind} through the resource bridge: ${hdrLabel}, ${text(item.hdrByteLength, '?')} bytes`));
            }
            const result = await webuiRef.resource.loadHDRBytes(item.hdrResourceRef);
            if (!isCurrent()) return;
            if (isRendererUnavailable(app)) {
                hdrRequest = null;
                if (window.TextureStudioDiagnostics && typeof window.TextureStudioDiagnostics.report === 'function') {
                    window.TextureStudioDiagnostics.report('HDR', '');
                }
                return;
            }
            if (typeof app.handleHDRBuffer !== 'function') {
                throw new Error('Texture Studio HDR loader is not ready.');
            }
            const applied = await app.handleHDRBuffer(result.buffer, hdrLabel, {
                flipX: isBlenderWorld,
                flipY: true
            }, isCurrent);
            if (!isCurrent()) return;
            if (applied) {
                request.applied = true;
            } else {
                hdrRequest = null;
                if (window.TextureStudioDiagnostics && typeof window.TextureStudioDiagnostics.report === 'function') {
                    window.TextureStudioDiagnostics.report('HDR', '');
                }
            }
        }).catch((error) => {
            if (!isCurrent()) return;
            hdrRequest = null;
            if (window.TextureStudioDiagnostics && typeof window.TextureStudioDiagnostics.report === 'function') {
                window.TextureStudioDiagnostics.report('HDR', t('bridge.hdrFailed', { kind: hdrKind, code: errorCode(error) }, `${hdrKind} load failed: ${errorCode(error)}`), 'error');
            }
        });
    }

    function renderMesh(snapshot) {
        if (snapshot.error) {
            if (meshRequest) meshRequest.supersede();
            meshRequest = null;
            resetMeshPreviewIfBlender();
            reportBridge(t('bridge.meshStateFailed', { code: errorCode(snapshot.error) }, `Mesh state read failed: ${errorCode(snapshot.error)}`), 'error');
        } else if (!snapshot.loading && snapshot.item) {
            loadMeshItem(snapshot.item).catch((error) => {
                console.warn('Texture Studio mesh load failed:', errorCode(error));
            });
        }
    }

    function isCurrentMesh(item) {
        return !!item && !!meshRequest && item.revision === meshRevision;
    }

    function meshFailure(error, isCurrent) {
        const failure = new Error(error?.message || errorCode(error), { cause: error });
        failure.code = error?.code;
        failure.isCurrentMesh = isCurrent;
        return failure;
    }

    function loadMeshItem(item) {
        if (!item || !Number.isSafeInteger(item.revision) || item.revision < meshRevision) {
            return Promise.resolve(null);
        }
        if (isCurrentMesh(item) && meshRequest.promise) return meshRequest.promise;
        if (meshRequest) meshRequest.supersede();
        meshRevision = item.revision;
        const request = {};
        const superseded = new Promise((resolve) => { request.supersede = () => resolve(null); });
        meshRequest = request;
        const isCurrent = () => meshRequest === request;
        request.promise = Promise.race([superseded, applyMeshItem(item, isCurrent)]).catch((error) => {
            if (!isCurrent()) return null;
            request.promise = null;
            resetMeshPreviewIfBlender();
            reportBridge(t('bridge.meshReadFailed', { code: errorCode(error) }, `Mesh read failed: ${errorCode(error)}`), 'error');
            throw meshFailure(error, isCurrent);
        });
        return request.promise;
    }

    async function applyMeshItem(item, isCurrent) {
        if (!canUseMesh(item)) {
            resetMeshPreviewIfBlender();
            if (item.reason && item.status !== 'empty') {
                reportBridge(t('bridge.meshUnavailable', { reason: item.reason }, `Mesh unavailable: ${item.reason}`), 'error');
            }
            return item;
        }
        if (!webuiRef || typeof webuiRef.resource?.arrayBuffer !== 'function') throw bridgeUnavailableError();
        if (!resourceKey(item.resourceRef)) {
            throw new Error(t('bridge.meshRefInvalid', {}, 'The mesh resource reference is invalid.'));
        }
        const app = await waitForApp();
        if (!isCurrent() || isRendererUnavailable(app)) return null;
        reportBridge(t('bridge.readingMesh', { name: text(item.objectName, item.id), bytes: text(item.byteLength, '?') }, `Reading mesh: ${text(item.objectName, item.id)}, ${text(item.byteLength, '?')} bytes`));
        const buffer = await webuiRef.resource.arrayBuffer(item.resourceRef);
        if (!isCurrent()) return null;
        if (isRendererUnavailable(app)) {
            reportBridge('');
            return null;
        }
        const applied = await app.handleMeshBuffer(item.resourceRef, buffer, item, isCurrent);
        if (!isCurrent()) return null;
        reportBridge('');
        return applied ? item : null;
    }

    function resetMeshPreviewIfBlender() {
        const app = window.app;
        const nextType = 'cube';
        if (app && app.selectedMeshType === 'blender' && typeof app.setMeshSelection === 'function') {
            app.setMeshSelection(nextType, { updateRenderer: false });
        }
        if (
            app
            && app.renderer
            && app.renderer.currentMeshType === 'blender'
            && typeof app.renderer.setMesh === 'function'
        ) {
            app.renderer.setMesh(nextType);
        }
    }

    function subscribeSource(webui) {
        if (!webui.state || typeof webui.state.store !== 'function') {
            throw bridgeUnavailableError();
        }
        return webui.state.store(STATE_KEY, {
            fields: SOURCE_FIELDS
        }, { shape: 'item' }).subscribe(renderSource);
    }

    function subscribeMesh(webui) {
        if (!webui.state || typeof webui.state.store !== 'function') {
            throw bridgeUnavailableError();
        }
        return webui.state.store(MESH_STATE_KEY, {
            fields: MESH_FIELDS
        }, { shape: 'item' }).subscribe(renderMesh);
    }

    function closeCurrentWindow(webui) {
        if (!webui.window || typeof webui.window.close !== 'function') {
            throw bridgeUnavailableError();
        }
        return webui.window.close({ reason: 'texture_studio_close' });
    }

    function requestClose() {
        const webuiPromise = webuiRef
            ? Promise.resolve(webuiRef)
            : waitForNexusWebUI().then(attachResourceKit);
        return webuiPromise.then(closeCurrentWindow).catch((error) => {
            console.warn('Texture Studio close failed:', errorCode(error));
            reportBridge(t('bridge.closeFailed', { code: errorCode(error) }, `Close failed: ${errorCode(error)}`), 'error');
            window.close();
        });
    }

    function canvasToPngBlob(canvas) {
        return new Promise((resolve, reject) => {
            if (!canvas || typeof canvas.toBlob !== 'function') {
                reject(Object.assign(new Error('Canvas PNG export is unavailable.'), { code: 'canvas_export_unavailable' }));
                return;
            }
            canvas.toBlob((blob) => {
                if (!blob) {
                    reject(Object.assign(new Error('Canvas PNG export failed.'), { code: 'canvas_export_failed' }));
                    return;
                }
                resolve(blob);
            }, 'image/png');
        });
    }

    function saveMap(mapType, canvas) {
        if (!webuiRef || !webuiRef.action || typeof webuiRef.action.callWithResource !== 'function') {
            return Promise.reject(bridgeUnavailableError());
        }
        const guard = lastSourceGuard;
        if (!guard || guard.refKey !== appliedSourceRefKey) {
            const error = new Error('Texture Studio source guard is unavailable.');
            error.code = 'source_guard_unavailable';
            return Promise.reject(error);
        }
        return canvasToPngBlob(canvas).then((blob) => webuiRef.action.callWithResource(SAVE_ACTION, {
            resource: blob,
            mime: 'image/png',
            params: {
                mapType: text(mapType, ''),
                storage: 'packed',
                targetId: guard.targetId,
                sourceNodeId: guard.sourceNodeId,
                nodeTreeId: guard.nodeTreeId,
                stateKey: guard.stateKey,
                canonicalKey: guard.canonicalKey,
                subscriptionId: guard.subscriptionId,
                snapshotRevision: guard.snapshotRevision
            }
        }));
    }

    function publishMesh(maxTriangles) {
        if (!webuiRef || !webuiRef.action || typeof webuiRef.action.call !== 'function') {
            return Promise.reject(bridgeUnavailableError());
        }
        const payload = Number.isInteger(maxTriangles) && maxTriangles > 0 ? { maxTriangles } : {};
        const previous = meshRequest;
        return webuiRef.action.call(PUBLISH_MESH_ACTION, payload).then(
            (result) => loadMeshItem(normalizeItem(result)),
            (error) => {
                const isCurrent = () => meshRequest === previous;
                if (!isCurrent()) return null;
                throw meshFailure(error, isCurrent);
            }
        );
    }

    function requestAnimationRedrawLease(lease) {
        const animation = webuiRef
            && webuiRef.__internal
            && webuiRef.__internal.animation;
        if (!animation || typeof animation.redrawLease !== 'function') {
            return Promise.resolve({ active: false });
        }
        const ttlMs = Number(lease && lease.ttlMs);
        const fps = Number(lease && lease.fps);
        return animation.redrawLease({
            ttlMs: Number.isFinite(ttlMs) && ttlMs >= 0 ? ttlMs : 650,
            fps: Number.isFinite(fps) && fps > 0 ? fps : 60
        }, { timeoutMs: 1000 }).catch((error) => {
            console.warn('Texture Studio animation redraw lease failed:', errorCode(error));
            return { active: false };
        });
    }

    window.TextureStudioBridge = Object.assign(window.TextureStudioBridge || {}, {
        requestClose,
        requestAnimationRedrawLease,
        publishMesh,
        isCurrentMesh,
        saveMap
    });

    function start() {
        waitForNexusWebUI().then((webui) => {
            webuiRef = attachResourceKit(webui);
            reportBridge(t('bridge.connectedWaiting', {}, 'Connected; waiting for the page to become ready.'));
            return webuiRef.ready();
        }).then(() => {
            return webuiRef.state.subscribe('plugin.i18n', {}, window.TextureStudioI18n.apply);
        }).then(() => {
            reportBridge(t('bridge.subscribing', {}, 'Connected; subscribing to Blender images and meshes.'));
            return Promise.all([subscribeSource(webuiRef), subscribeMesh(webuiRef)]);
        }).catch((error) => {
            console.warn('Texture Studio bridge unavailable:', errorCode(error));
            reportBridge(t('bridge.unavailable', { code: errorCode(error) }, `Unavailable: ${errorCode(error)}`), 'error');
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start, { once: true });
    } else {
        start();
    }
}());
