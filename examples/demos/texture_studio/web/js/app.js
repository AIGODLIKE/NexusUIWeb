// ========================================
// Main Application
// ========================================

const TEXT = {
    webgl_error: 'WebGL is unavailable; some features may not work',
    init_processor_fail: 'Failed to initialize the image processor',
    loading: 'Loading image…',
    load_success: 'Image loaded; generating material maps…',
    load_fail: 'Failed to load image',
    reset_defaults: 'Reset Defaults',
    params_reset: 'Parameters reset',
    source_required: 'Select a source image in Blender first',
    generating: 'Generating ',
    generate_success: ' generated',
    generate_fail: 'Failed to generate ',
    need_maps: 'Generate AO, roughness, and metallic maps first',
    generate_first: 'Generate maps first',
    saving: 'Writing back ',
    save_success: ' written back to Blender',
    save_fail: 'Write-back failed',
    save_bridge_unavailable: 'The Blender write-back bridge is unavailable',
    mesh_bridge_unavailable: 'The Blender mesh bridge is unavailable',
    mesh_loading: 'Loading the active object…',
    mesh_success: 'Switched to active object: ',
    mesh_fail: 'Failed to load model',
    settings_title: ' Settings',
    diffuse: 'Diffuse', height: 'Height', normal: 'Normal', metallic: 'Metallic',
    roughness: 'Roughness', ao: 'AO', edge: 'Edge', combined: 'Combined',
    Brightness: 'Brightness', Contrast: 'Contrast', Saturation: 'Saturation', Hue: 'Hue',
    Displacement: 'Displacement', Intensity: 'Intensity', Subdivision: 'Subdivision',
    Strength: 'Strength', 'Filter Step': 'Filter Step', Blur: 'Blur', Format: 'Format',
    Invert: 'Invert', Threshold: 'Threshold', Smoothness: 'Smoothness', Base: 'Base',
    Details: 'Details', Spread: 'Spread', all_maps_generated: 'All material maps generated',
    some_maps_generated: 'Generated {succeeded} material maps, {failed} failed',
    no_maps_generated: 'Failed to generate any material maps'
};

const TEXT_KEYS = {
    webgl_error: 'webgl.error', init_processor_fail: 'processor.initFailed', loading: 'image.loading',
    load_success: 'image.loaded', load_fail: 'image.loadFailed', reset_defaults: 'tuning.reset',
    params_reset: 'params.reset', source_required: 'source.required', generating: 'generate.running',
    generate_success: 'generate.success', generate_fail: 'generate.failed', need_maps: 'generate.needOrm',
    generate_first: 'generate.first', saving: 'save.running', save_success: 'save.success',
    save_fail: 'save.failed', save_bridge_unavailable: 'save.bridgeUnavailable',
    mesh_bridge_unavailable: 'mesh.bridgeUnavailable', mesh_loading: 'mesh.loading',
    mesh_success: 'mesh.success', mesh_fail: 'mesh.failed', settings_title: 'tuning.settings',
    diffuse: 'map.diffuse', height: 'map.height', normal: 'map.normal', metallic: 'map.metallic',
    roughness: 'map.roughness', ao: 'map.ao', edge: 'map.edge', combined: 'map.combined',
    all_maps_generated: 'generate.allDone', some_maps_generated: 'generate.partial',
    no_maps_generated: 'generate.allFailed'
};

Object.keys(TEXT).forEach((key) => {
    if (!TEXT_KEYS[key] && /^[A-Z]/.test(key)) TEXT_KEYS[key] = `param.${key}`;
});

window.TextureStudioI18n = (() => {
    let messages = Object.create(null);

    function t(key, values = {}, fallback = key) {
        let result = String(messages[key] ?? fallback);
        Object.entries(values).forEach(([name, value]) => {
            result = result.replaceAll(`{${name}}`, String(value));
        });
        return result;
    }

    function apply(snapshot) {
        const item = snapshot?.item || {};
        messages = item.messages || Object.create(null);
        document.documentElement.lang = item.locale || 'en';
        document.title = t('page.title', {}, 'Nexus UI Web · Texture Studio');
        document.querySelectorAll('[data-i18n]').forEach((element) => {
            element.textContent = t(element.dataset.i18n, {}, element.textContent);
        });
        document.querySelectorAll('[data-i18n-aria-label]').forEach((element) => {
            element.setAttribute('aria-label', t(element.dataset.i18nAriaLabel, {}, element.getAttribute('aria-label')));
        });
        document.querySelectorAll('[data-i18n-alt]').forEach((element) => {
            element.setAttribute('alt', t(element.dataset.i18nAlt, {}, element.getAttribute('alt')));
        });
        if (window.app && typeof window.app.applyI18n === 'function') window.app.applyI18n();
    }

    return { apply, t };
})();

const DEFAULT_TUNING_PARAMS = Object.freeze({
    diffuse: Object.freeze({ brightness: 0.0, contrast: 1.0, saturation: 1.0, hue: 0.0 }),
    height: Object.freeze({ intensity: 2.0, blur0Weight: 0.15, blur1Weight: 0.19, blur2Weight: 0.24, blur3Weight: 0.42, displacementScale: 0.0, subdivision: 128, invert: false }),
    normal: Object.freeze({ strength: 2.0, levelBlur: 0.0, step: 1.0, type: 'opengl' }),
    metallic: Object.freeze({ threshold: 0.5, smoothness: 0.1 }),
    roughness: Object.freeze({ baseRoughness: 0.3, normalInfluence: 0.5 }),
    ao: Object.freeze({ aoStrength: 1.0, aoSpread: 3.0, aoSamples: 16 }),
    edge: Object.freeze({ edgeStrength: 2.0, threshold: 0.3 })
});

function cloneDefaultTuningParams() {
    return Object.fromEntries(
        Object.entries(DEFAULT_TUNING_PARAMS).map(([key, value]) => [key, { ...value }])
    );
}

class PBRGenApp {
    constructor() {
        this.processor = null;
        this.renderer = null;
        this.sourceImage = null;
        this.maps = {
            height: null,
            diffuse: null,
            normal: null,
            metallic: null,
            roughness: null,
            ao: null,
            edge: null,
            combined: null
        };
        this.texturePreview = {
            isOpen: false,
            mapType: null,
            sourceCanvas: null,
            zoom: 1,
            fitScale: 1,
            panX: 0,
            panY: 0,
            imageRect: null,
            isDragging: false,
            dragPointerId: null,
            dragStartX: 0,
            dragStartY: 0,
            dragPanX: 0,
            dragPanY: 0
        };
        this.selectedMeshType = 'cube';

        this.tuningParams = cloneDefaultTuningParams();

        this.tuningConfig = {
            diffuse: [
                { id: 'brightness', label: 'Brightness', min: -0.5, max: 0.5, step: 0.01 },
                { id: 'contrast', label: 'Contrast', min: 0.0, max: 2.0, step: 0.01 },
                { id: 'saturation', label: 'Saturation', min: 0.0, max: 2.0, step: 0.01 },
                { id: 'hue', label: 'Hue', min: -1.0, max: 1.0, step: 0.01 }
            ],
            height: [
                { id: 'displacementScale', label: 'Displacement', min: 0.0, max: 0.5, step: 0.001 },
                { id: 'intensity', label: 'Intensity', min: 0.0, max: 10.0, step: 0.1 },
                { id: 'subdivision', label: 'Subdivision', min: 16, max: 512, step: 16 },
                { id: 'invert', label: 'Invert', type: 'checkbox' }
            ],
            normal: [
                { id: 'strength', label: 'Strength', min: 0.1, max: 20.0, step: 0.1 },
                { id: 'step', label: 'Filter Step', min: 1.0, max: 5.0, step: 0.1 },
                { id: 'levelBlur', label: 'Blur', min: 0.0, max: 10.0, step: 0.1 },
                {
                    id: 'type', label: 'Format', type: 'segmented', options: [
                        { value: 'opengl', text: 'GL' },
                        { value: 'directx', text: 'DX' }
                    ]
                }
            ],
            metallic: [
                { id: 'threshold', label: 'Threshold', min: 0.0, max: 1.0, step: 0.01 },
                { id: 'smoothness', label: 'Smoothness', min: 0.0, max: 1.0, step: 0.01 }
            ],
            roughness: [
                { id: 'baseRoughness', label: 'Base', min: 0.0, max: 1.0, step: 0.01 },
                { id: 'normalInfluence', label: 'Details', min: 0.0, max: 1.0, step: 0.01 }
            ],
            ao: [
                { id: 'aoStrength', label: 'Strength', min: 0.0, max: 5.0, step: 0.1 },
                { id: 'aoSpread', label: 'Spread', min: 0.0, max: 10.0, step: 0.1 }
            ],
            edge: [
                { id: 'edgeStrength', label: 'Strength', min: 0.0, max: 10.0, step: 0.1 },
                { id: 'threshold', label: 'Threshold', min: 0.0, max: 1.0, step: 0.01 }
            ]
        };

        this.pendingTuning = new Set();
        this.tuningWork = null;
        this.debouncedFlush = Utils.debounce(() => this.flushTuning(), 50);

        this.init();
    }

    t(key, values = {}) {
        return window.TextureStudioI18n.t(TEXT_KEYS[key] || key, values, TEXT[key] || key);
    }

    applyI18n() {
        if (this.renderer && typeof this.renderer.applyI18n === 'function') {
            this.renderer.applyI18n();
        }
        if (this.texturePreview.isOpen && this.texturePreview.mapType) {
            const title = document.getElementById('texturePreviewTitle');
            if (title) title.textContent = window.TextureStudioI18n.t(
                'preview.mapTitle',
                { map: this.getMapName(this.texturePreview.mapType) },
                `${this.getMapName(this.texturePreview.mapType)} Preview`
            );
        }
        const popup = document.getElementById('tuningPopup');
        if (popup && popup.style.display !== 'none') {
            const active = document.querySelector('.btn-tune.active');
            if (active?.dataset.target) this.openTuningPopup(active.dataset.target);
        }
    }

    getMapName(type) {
        return this.t(type);
    }

    setRendererDiagnostics(message, level = 'error') {
        Utils.reportDiagnostic('3D', message, level);
    }

    setImageDiagnostics(message, level = 'info') {
        Utils.reportDiagnostic(window.TextureStudioI18n.t('diagnostic.image', {}, 'Image'), message, level);
    }

    rendererErrorMessage(error) {
        const message = error && error.message ? error.message : String(error || 'unknown');
        const name = error && error.name ? `${error.name}: ` : '';
        return `${name}${message}`;
    }

    async init() {
        // Check WebGL support
        if (!Utils.checkWebGLSupport()) {
            this.setRendererDiagnostics(window.TextureStudioI18n.t('diagnostic.webglUnavailable', {}, 'WebGL unavailable: CEF did not create a WebGL context.'));
            Utils.showToast(this.t('webgl_error'), 'error');
            return;
        }
        this.setRendererDiagnostics(window.TextureStudioI18n.t('diagnostic.rendererStarting', {}, 'WebGL available; initializing the 3D renderer…'), 'info');

        // Initialize processor
        try {
            this.processor = new ImageProcessor();
        } catch (err) {
            console.error('Failed to initialize processor:', err);
            Utils.showToast(this.t('init_processor_fail'), 'error');
        }

        // Initialize 3D renderer
        try {
            const canvas = document.getElementById('previewCanvas');
            const RendererClass = await this.waitForRenderer3D();
            this.renderer = new RendererClass(canvas);
            this.setRendererDiagnostics('', 'info');
        } catch (err) {
            console.error('Failed to initialize renderer:', err);
            this.setRendererDiagnostics(window.TextureStudioI18n.t('diagnostic.rendererFailed', { error: this.rendererErrorMessage(err) }, `3D renderer initialization failed: ${this.rendererErrorMessage(err)}`));
        }

        this.setupEventListeners();
    }

    waitForRenderer3D(timeoutMs = 5000) {
        if (window.Renderer3D) {
            return Promise.resolve(window.Renderer3D);
        }

        return new Promise((resolve, reject) => {
            const start = performance.now();
            const tick = () => {
                if (window.Renderer3D) {
                    resolve(window.Renderer3D);
                    return;
                }

                if (performance.now() - start > timeoutMs) {
                    reject(new Error('Renderer3D is not available'));
                    return;
                }

                requestAnimationFrame(tick);
            };

            tick();
        });
    }

    waitForRenderer(timeoutMs = 5000) {
        if (this.renderer) {
            return Promise.resolve(this.renderer);
        }
        return new Promise((resolve, reject) => {
            const start = performance.now();
            const tick = () => {
                if (this.renderer) {
                    resolve(this.renderer);
                    return;
                }
                if (performance.now() - start > timeoutMs) {
                    reject(new Error('Renderer is not ready'));
                    return;
                }
                requestAnimationFrame(tick);
            };
            tick();
        });
    }

    async handleHDRBuffer(buffer, label, options, isCurrent) {
        const renderer = await this.waitForRenderer();
        if (isCurrent && !isCurrent()) return;
        if (typeof renderer.loadHDRBuffer !== 'function') {
            throw new Error('Renderer HDR buffer loader is not ready.');
        }
        return renderer.loadHDRBuffer(buffer, label || 'Resource Bridge HDR', options);
    }

    async handleMeshBuffer(resourceRef, buffer, item, isCurrent) {
        const renderer = await this.waitForRenderer();
        if (!isCurrent()) return;
        if (typeof renderer.loadMeshBuffer !== 'function') {
            throw new Error('Renderer mesh buffer loader is not ready.');
        }
        renderer.loadMeshBuffer(resourceRef, buffer, item);
        this.setMeshSelection('blender', { updateRenderer: false });
    }

    setupEventListeners() {
        const windowCloseBtn = document.getElementById('windowCloseBtn');
        if (windowCloseBtn) {
            windowCloseBtn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (window.TextureStudioBridge && typeof window.TextureStudioBridge.requestClose === 'function') {
                    window.TextureStudioBridge.requestClose();
                } else {
                    window.close();
                }
            });
        }

        // 3. Map Card Actions (Event Delegation or Individual Binding)
        document.querySelectorAll('.map-card').forEach(card => {
            const mapType = card.dataset.mapType;

            // Save back to Blender
            const downloadBtn = card.querySelector('[data-action="download"]');
            if (downloadBtn) {
                downloadBtn.addEventListener('click', (e) => {
                    e.stopPropagation();
                    this.saveMap(mapType);
                });
            }

            const mapBody = card.querySelector('.map-body');
            if (mapBody) {
                mapBody.addEventListener('click', (e) => {
                    e.stopPropagation();
                    this.openTexturePreview(mapType);
                    this.openTuningPopup(mapType);
                });
            }

        });

        this.setupTexturePreviewEvents();

        // 5. 3D Preview Controls
        document.querySelectorAll('.mesh-option').forEach(button => {
            button.addEventListener('click', (e) => {
                e.preventDefault();
                this.setMeshSelection(e.currentTarget.dataset.mesh);
            });
        });
        this.setMeshSelection('cube', { updateRenderer: false });

        const activeMeshBtn = document.getElementById('activeMeshBtn');
        if (activeMeshBtn) {
            activeMeshBtn.addEventListener('click', (e) => {
                e.preventDefault();
                this.useActiveMesh();
            });
        }


        const hdrBlur = document.getElementById('hdrBlur');
        const hdrBlurInput = document.getElementById('hdrBlurInput');

        const clampHdrBlur = (value) => {
            const number = Number.parseFloat(value);
            if (!Number.isFinite(number)) return 0;
            return Math.min(1, Math.max(0, number));
        };

        const updateHdrBlur = (source) => {
            const rawValue = source === 'input' && hdrBlurInput ? hdrBlurInput.value : hdrBlur && hdrBlur.value;
            const blur = clampHdrBlur(rawValue);
            if (hdrBlur) hdrBlur.value = String(blur);
            if (hdrBlurInput) hdrBlurInput.value = blur.toFixed(2);
            if (this.renderer && typeof this.renderer.setEnvironmentBlur === 'function') {
                this.renderer.setEnvironmentBlur(blur);
            }
        };

        if (hdrBlur) {
            hdrBlur.addEventListener('input', () => updateHdrBlur('slider'));
        }
        if (hdrBlurInput) {
            hdrBlurInput.addEventListener('change', () => updateHdrBlur('input'));
            hdrBlurInput.addEventListener('blur', () => updateHdrBlur('input'));
        }
        updateHdrBlur('slider');

        this.setupTuningUI();
    }

    setMeshSelection(meshType, options = {}) {
        if (!meshType) return;
        this.selectedMeshType = meshType;
        const updateRenderer = options.updateRenderer !== false;
        document.querySelectorAll('.mesh-option').forEach(button => {
            const active = button.dataset.mesh === meshType;
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });

        const activeMeshBtn = document.getElementById('activeMeshBtn');
        if (activeMeshBtn) {
            const active = meshType === 'blender';
            activeMeshBtn.classList.toggle('active', active);
            activeMeshBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
        }

        if (updateRenderer && meshType !== 'blender' && this.renderer) {
            this.renderer.setMesh(meshType);
        }
    }

    setMeshControlsDisabled(disabled) {
        document.querySelectorAll('.mesh-option').forEach(button => {
            button.disabled = disabled;
        });
        const activeMeshBtn = document.getElementById('activeMeshBtn');
        if (activeMeshBtn) activeMeshBtn.disabled = disabled;
    }

    setupTuningUI() {
        const tuningBar = document.querySelector('.map-tuning-bar');
        const popup = document.getElementById('tuningPopup');
        const closeBtn = document.getElementById('closeTuningBtn');

        if (tuningBar) {
            tuningBar.addEventListener('click', (e) => {
                if (e.target.classList.contains('btn-tune')) {
                    const mapType = e.target.dataset.target;

                    document.querySelectorAll('.btn-tune').forEach(btn => btn.classList.remove('active'));
                    e.target.classList.add('active');

                    this.openTuningPopup(mapType);
                }
            });
        }

        if (closeBtn && popup) {
            closeBtn.addEventListener('click', () => {
                this.closeTuningPopup();
            });
        }
    }

    openTuningPopup(mapType) {
        const popup = document.getElementById('tuningPopup');
        const title = document.getElementById('tuningTitle');
        const container = document.getElementById('tuningControls');
        const config = this.tuningConfig[mapType];

        if (!popup || !container) return;

        document.querySelectorAll('.btn-tune').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.target === mapType);
        });

        if (title) title.textContent = `${this.getMapName(mapType)}${this.t('settings_title')}`;
        container.innerHTML = '';

        if (!config) {
            container.innerHTML = `
                <div class="tuning-empty">
                    <strong>${this.getMapName(mapType)}</strong>
                    <span>${window.TextureStudioI18n.t('tuning.none', {}, 'This map is composed from other maps and has no independent settings.')}</span>
                </div>
            `;
            popup.style.display = 'flex';
            return;
        }

        config.forEach(item => {
            const wrapper = document.createElement('div');
            wrapper.className = 'tuning-control';

            const currentValue = this.tuningParams[mapType][item.id];

            if (item.type === 'segmented') {
                wrapper.classList.add('tuning-control-segmented');
                wrapper.innerHTML = `
                    <label>
                        <span>${this.t(item.label)}</span>
                    </label>
                    <div class="tuning-segmented" role="group" aria-label="${this.t(item.label)}">
                        ${item.options.map(opt => {
                            const active = currentValue === opt.value;
                            return `
                                <button class="tuning-segment${active ? ' active' : ''}"
                                    type="button"
                                    data-param="${item.id}"
                                    data-value="${opt.value}"
                                    aria-pressed="${active ? 'true' : 'false'}">
                                    ${opt.text}
                                </button>
                            `;
                        }).join('')}
                    </div>
                `;

                const buttons = wrapper.querySelectorAll('.tuning-segment');
                buttons.forEach(button => {
                    button.addEventListener('click', (e) => {
                        const selected = e.currentTarget.dataset.value;
                        this.updateTuningParam(mapType, item.id, selected);
                        buttons.forEach(candidate => {
                            const active = candidate.dataset.value === selected;
                            candidate.classList.toggle('active', active);
                            candidate.setAttribute('aria-pressed', active ? 'true' : 'false');
                        });
                    });
                });
            } else if (item.type === 'checkbox') {
                wrapper.classList.add('tuning-control-checkbox');
                wrapper.innerHTML = `
                    <label>
                        <span>${this.t(item.label)}</span>
                        <input type="checkbox" data-param="${item.id}" ${currentValue ? 'checked' : ''}>
                    </label>
                `;

                const input = wrapper.querySelector('input');
                input.addEventListener('change', (e) => {
                    this.updateTuningParam(mapType, item.id, e.target.checked);
                });
            } else {
                wrapper.innerHTML = `
                    <label>
                        <span>${this.t(item.label)}</span>
                        <span class="val">${typeof currentValue === 'number' ? currentValue.toFixed(2) : currentValue}</span>
                    </label>
                    <input type="range"
                        min="${item.min}"
                        max="${item.max}"
                        step="${item.step}"
                        value="${currentValue}"
                        data-param="${item.id}">
                `;

                const input = wrapper.querySelector('input');
                const valDisplay = wrapper.querySelector('.val');

                input.addEventListener('input', (e) => {
                    const val = parseFloat(e.target.value);
                    valDisplay.textContent = val.toFixed(2);
                    this.updateTuningParam(mapType, item.id, val);
                });
            }

            container.appendChild(wrapper);
        });

        const resetButton = document.createElement('button');
        resetButton.className = 'btn-text';
        resetButton.textContent = this.t('reset_defaults');
        resetButton.style.marginTop = '8px';
        resetButton.style.width = '100%';
        resetButton.addEventListener('click', () => {
            this.resetTuningParams(mapType);
            this.openTuningPopup(mapType);
        });
        container.appendChild(resetButton);

        popup.style.display = 'flex';
    }

    resetTuningParams(mapType) {
        const defaults = DEFAULT_TUNING_PARAMS[mapType];

        if (defaults) {
            this.tuningParams[mapType] = { ...defaults };

            if (mapType === 'height' && this.renderer) {
                this.renderer.setDisplacementScale(defaults.displacementScale);
                this.renderer.setSubdivision(defaults.subdivision);
            }

            this.scheduleTuning(mapType);
            Utils.showToast(this.t('params_reset'), 'success');
        }
    }

    resetAllTuningParams() {
        this.tuningParams = cloneDefaultTuningParams();

        if (this.renderer) {
            this.renderer.setDisplacementScale(DEFAULT_TUNING_PARAMS.height.displacementScale);
            this.renderer.setSubdivision(DEFAULT_TUNING_PARAMS.height.subdivision);
        }
    }

    closeTuningPopup() {
        const popup = document.getElementById('tuningPopup');
        if (popup) popup.style.display = 'none';

        document.querySelectorAll('.btn-tune').forEach(btn => btn.classList.remove('active'));
    }

    updateTuningParam(mapType, param, value) {
        if (this.tuningParams[mapType]) {
            this.tuningParams[mapType][param] = value;

            if (mapType === 'height') {
                if (param === 'displacementScale' && this.renderer) {
                    this.renderer.setDisplacementScale(value);
                    return;
                }
                if (param === 'subdivision' && this.renderer) {
                    this.renderer.setSubdivision(value);
                    return;
                }
            }

            this.scheduleTuning(mapType);
        }
    }

    scheduleTuning(mapType) {
        this.pendingTuning.add(mapType);
        this.debouncedFlush();
    }

    flushTuning() {
        if (this.pendingTuning.size && !this.tuningWork) {
            this.tuningWork = this.generateTunedMaps().finally(() => {
                this.tuningWork = null;
            });
        }
        return this.tuningWork;
    }

    async generateTunedMaps() {
        while (this.pendingTuning.size) {
            const source = this.sourceImage;
            const types = [...this.pendingTuning];
            this.pendingTuning.clear();
            for (const type of types) {
                if (this.sourceImage !== source) break;
                await this.generateMap(type, true);
            }
        }
    }

    async handleImageElement(img, label = 'BlenderTexture') {
        if (!img) {
            return false;
        }
        this.setImageDiagnostics(window.TextureStudioI18n.t('diagnostic.importing', { label }, `Importing: ${label}`));
        Utils.showLoading(true, this.t('loading'));
        try {
            const canvas = Utils.resizeImage(img, 2048, 2048);

            this.sourceImage = canvas;
            this.pendingTuning.clear();
            this.resetAllTuningParams();
            this.closeTexturePreview();
            for (const mapType of Object.keys(this.maps)) {
                this.maps[mapType] = null;
                this.updateMapCanvas(mapType, null);
            }
            if (this.renderer) this.renderer.resetMaterial();

            this.updateSourcePreview(canvas);
            this.updateStats(img);

            this.maps.diffuse = canvas;
            this.updateMapCanvas('diffuse', canvas);

            if (this.renderer) {
                this.renderer.setMaterial('diffuse', canvas);
            }

            this.setImageDiagnostics('');
            Utils.showToast(this.t('load_success'), 'success');
            setTimeout(() => {
                if (this.sourceImage === canvas) this.generateAllMaps();
            }, 100);
            return true;
        } catch (err) {
            console.error('Failed to import image:', err);
            this.setImageDiagnostics(window.TextureStudioI18n.t('diagnostic.importFailed', { label, error: this.rendererErrorMessage(err) }, `Import failed: ${label}, ${this.rendererErrorMessage(err)}`), 'error');
            Utils.showToast(this.t('load_fail'), 'error');
            return false;
        } finally {
            Utils.showLoading(false);
        }
    }

    updateSourcePreview(canvas) {
        const preview = document.getElementById('sourcePreview');
        const container = document.getElementById('previewContainer');
        const sourcePlaceholder = document.querySelector('.source-placeholder');

        if (preview && container && sourcePlaceholder) {
            preview.src = canvas.toDataURL();

            sourcePlaceholder.style.display = 'none';
            container.style.display = 'block';

            // Force layout update
            container.style.opacity = '1';
        } else {
            console.error('Preview elements not found');
        }
    }

    updateStats(img) {
        const processSize = document.getElementById('processSize');
        if (processSize) {
            processSize.textContent = `${img.width} × ${img.height}`;
        }
    }

    async generateMap(mapType, isTuning = false, batchSuccesses = null) {
        if (!this.sourceImage && mapType !== 'normal' && mapType !== 'ao' && mapType !== 'edge') {
            if (!batchSuccesses) Utils.showToast(this.t('source_required'), 'warning');
            return;
        }

        if (!isTuning && !batchSuccesses) Utils.showLoading(true, `${this.t('generating')}${this.getMapName(mapType)}…`);
        const sourceImage = this.sourceImage;
        const startedAt = performance.now();

        try {
            let result;

            switch (mapType) {
                case 'diffuse':
                    result = await this.generateDiffuseMap();
                    break;
                case 'height':
                    result = await this.generateHeightMap();
                    break;
                case 'normal':
                    result = await this.generateNormalMap(batchSuccesses);
                    break;
                case 'metallic':
                    result = await this.generateMetallicMap();
                    break;
                case 'roughness':
                    result = await this.generateRoughnessMap(batchSuccesses);
                    break;
                case 'ao':
                    result = await this.generateAOMap(batchSuccesses);
                    break;
                case 'edge':
                    result = await this.generateEdgeMap(batchSuccesses);
                    break;
                case 'combined':
                    result = await this.generateCombinedMap(batchSuccesses);
                    break;
                default:
                    throw new Error(`Unknown map type: ${mapType}`);
            }

            if (result && this.sourceImage === sourceImage) {
                const canvas = this.processor.toCanvas(result);
                this.updateMapCanvas(mapType, canvas);

                if (this.renderer) {
                    this.renderer.setMaterial(mapType, canvas);
                    // Ensure displacement scale matches current tuning params
                    if (mapType === 'height') {
                        this.renderer.setDisplacementScale(this.tuningParams.height.displacementScale);
                    }
                }

                this.maps[mapType] = canvas;
                const duration = performance.now() - startedAt;
                const timeEl = document.getElementById('processTime');
                if (timeEl) timeEl.textContent = Utils.formatTime(duration);

                batchSuccesses?.add(mapType);
                if (!isTuning && !batchSuccesses) Utils.showToast(`${this.getMapName(mapType)}${this.t('generate_success')}`, 'success');
                return;

            }
        } catch (err) {
            console.error(`Failed to generate ${mapType}:`, err);
            if (!batchSuccesses) Utils.showToast(`${this.t('generate_fail')}${this.getMapName(mapType)}`, 'error');
        } finally {
            // Full generation already builds ORM last. Single-map edits share one pending rebuild.
            if (!batchSuccesses && this.sourceImage === sourceImage && ['ao', 'roughness', 'metallic'].includes(mapType)) {
                this.scheduleTuning('combined');
            }
            if (!isTuning && !batchSuccesses) Utils.showLoading(false);
        }
        if (this.sourceImage === sourceImage) {
            this.maps[mapType] = null;
            this.updateMapCanvas(mapType, null);
        }
    }

    // Map Generation Methods
    async generateDiffuseMap() {
        return this.processor.processDiffuse(this.sourceImage, this.tuningParams.diffuse);
    }

    async generateHeightMap() {
        return this.processor.generateHeightMap(this.sourceImage, this.tuningParams.height);
    }

    async generateNormalMap(batchSuccesses) {
        if (!this.maps.height) {
            // Note: If tuning normal without height generated properly (first run), we might need to gen height first.
            // But usually flow is sequential or height is already there.
            if (this.sourceImage && !this.maps.height) await this.generateMap('height', false, batchSuccesses);
        }
        if (!this.maps.height) return null; // Should not happen if height gen succeeded

        return this.processor.generateNormalMap(this.maps.height, this.tuningParams.normal);
    }

    async generateMetallicMap() {
        return this.processor.generateMetallicMap(this.sourceImage, this.tuningParams.metallic);
    }

    async generateRoughnessMap(batchSuccesses) {
        if (!this.maps.normal) {
            if (this.sourceImage && !this.maps.normal) await this.generateMap('normal', false, batchSuccesses);
        }
        return this.processor.generateRoughnessMap(this.sourceImage, this.maps.normal || this.sourceImage, this.tuningParams.roughness);
    }

    async generateAOMap(batchSuccesses) {
        if (!this.maps.normal || !this.maps.height) {
            // Auto generate dependencies if missing during tuning
            if (!this.maps.height) await this.generateMap('height', false, batchSuccesses);
            if (!this.maps.normal) await this.generateMap('normal', false, batchSuccesses);
        }
        return this.processor.generateAOMap(this.maps.normal, this.maps.height, this.tuningParams.ao);
    }

    async generateEdgeMap(batchSuccesses) {
        if (!this.maps.normal) {
            if (!this.maps.normal) await this.generateMap('normal', false, batchSuccesses);
        }
        return this.processor.generateEdgeMap(this.maps.normal, this.tuningParams.edge);
    }

    async generateCombinedMap(batchSuccesses) {
        if (!this.maps.ao || !this.maps.roughness || !this.maps.metallic) {
            if (!batchSuccesses) Utils.showToast(this.t('need_maps'), 'warning');
            return null;
        }
        return this.processor.combineORMMap(this.maps.ao, this.maps.roughness, this.maps.metallic);
    }

    async generateAllMaps() {
        if (!this.sourceImage) {
            Utils.showToast(this.t('source_required'), 'warning');
            return;
        }

        const maps = ['height', 'normal', 'metallic', 'roughness', 'ao', 'edge', 'combined'];
        const sourceImage = this.sourceImage;
        const batchSuccesses = new Set();
        for (const mapType of maps) {
            await this.generateMap(mapType, false, batchSuccesses);
            if (this.sourceImage !== sourceImage) return;
        }

        const succeeded = maps.filter((mapType) => batchSuccesses.has(mapType)).length;
        const failed = maps.length - succeeded;
        if (failed === 0) {
            Utils.showToast(this.t('all_maps_generated'), 'success');
        } else if (succeeded === 0) {
            Utils.showToast(this.t('no_maps_generated'), 'error');
        } else {
            Utils.showToast(this.t('some_maps_generated', { succeeded, failed }), 'warning');
        }
    }

    async saveMap(mapType) {
        const source = this.sourceImage;
        await this.flushTuning();
        if (this.sourceImage !== source) return;
        const canvas = this.maps[mapType];
        if (!canvas) {
            Utils.showToast(this.t('generate_first'), 'warning');
            return;
        }

        const bridge = window.TextureStudioBridge;
        if (!bridge || typeof bridge.saveMap !== 'function') {
            Utils.showToast(this.t('save_bridge_unavailable'), 'error');
            return;
        }

        Utils.showLoading(true, `${this.t('saving')}${this.getMapName(mapType)}…`);
        try {
            await bridge.saveMap(mapType, canvas);
            Utils.showToast(`${this.getMapName(mapType)}${this.t('save_success')}`, 'success');
            if (typeof bridge.requestClose === 'function') {
                await bridge.requestClose();
            }
        } catch (err) {
            console.error(`Failed to save ${mapType} to Blender:`, err);
            Utils.showToast(`${this.t('save_fail')}：${this.rendererErrorMessage(err)}`, 'error');
        } finally {
            Utils.showLoading(false);
        }
    }

    async useActiveMesh() {
        const bridge = window.TextureStudioBridge;
        if (!bridge || typeof bridge.publishMesh !== 'function') {
            Utils.showToast(this.t('mesh_bridge_unavailable'), 'error');
            return;
        }

        this.setMeshControlsDisabled(true);
        Utils.showLoading(true, this.t('mesh_loading'));
        try {
            const item = await bridge.publishMesh();
            if (!bridge.isCurrentMesh(item)) return;
            if (item.status !== 'ready') throw new Error(item.reason || this.t('mesh_fail'));
            const name = item.objectName ? `：${item.objectName}` : '';
            Utils.showToast(`${this.t('mesh_success')}${name}`, 'success');
        } catch (err) {
            if (err?.isCurrentMesh && !err.isCurrentMesh()) return;
            console.error('Failed to load active Blender mesh:', err);
            Utils.showToast(`${this.t('mesh_fail')}：${this.rendererErrorMessage(err)}`, 'error');
        } finally {
            this.setMeshControlsDisabled(false);
            Utils.showLoading(false);
        }
    }

    updateMapCanvas(mapType, sourceCanvas) {
        const card = document.querySelector(`.map-card[data-map-type="${mapType}"]`);
        if (!card) return;

        const canvas = card.querySelector('canvas');
        if (canvas) {
            if (sourceCanvas) {
                canvas.width = sourceCanvas.width;
                canvas.height = sourceCanvas.height;
                canvas.getContext('2d').drawImage(sourceCanvas, 0, 0);
            } else {
                canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
            }
        }

        if (this.texturePreview.isOpen && this.texturePreview.mapType === mapType) {
            this.texturePreview.sourceCanvas = sourceCanvas;
            this.drawTexturePreview();
        }
    }

    setupTexturePreviewEvents() {
        const overlay = document.getElementById('texturePreviewOverlay');
        const stage = document.getElementById('texturePreviewStage');
        const closeBtn = document.getElementById('texturePreviewClose');

        if (!overlay || !stage) return;

        if (closeBtn) {
            closeBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                this.closeTexturePreview();
            });
        }

        overlay.addEventListener('pointerdown', (e) => {
            if (stage.contains(e.target)) return;
            if (closeBtn && closeBtn.contains(e.target)) return;
            this.closeTexturePreview();
        });
        stage.addEventListener('pointerdown', (e) => this.handleTexturePreviewPointerDown(e));
        stage.addEventListener('pointermove', (e) => this.handleTexturePreviewPointerMove(e));
        stage.addEventListener('pointerup', (e) => this.endTexturePreviewDrag(e));
        stage.addEventListener('pointercancel', (e) => this.endTexturePreviewDrag(e));
        stage.addEventListener('wheel', (e) => this.handleTexturePreviewWheel(e), { passive: false });
        stage.addEventListener('dblclick', (e) => this.handleTexturePreviewDoubleClick(e));
        stage.addEventListener('auxclick', (e) => e.preventDefault());
        stage.addEventListener('contextmenu', (e) => e.preventDefault());

        window.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && this.texturePreview.isOpen) {
                this.closeTexturePreview();
            }
        });

        window.addEventListener('resize', () => {
            if (this.texturePreview.isOpen) {
                this.drawTexturePreview();
            }
        });
    }

    openTexturePreview(mapType) {
        const sourceCanvas = this.maps[mapType];
        if (!sourceCanvas) {
            Utils.showToast(this.t('generate_first'), 'warning');
            return;
        }

        const overlay = document.getElementById('texturePreviewOverlay');
        const title = document.getElementById('texturePreviewTitle');
        if (!overlay) return;

        this.texturePreview.isOpen = true;
        this.texturePreview.mapType = mapType;
        this.texturePreview.sourceCanvas = sourceCanvas;
        this.texturePreview.zoom = 1;
        this.texturePreview.panX = 0;
        this.texturePreview.panY = 0;
        this.texturePreview.isDragging = false;
        this.texturePreview.dragPointerId = null;

        if (title) title.textContent = window.TextureStudioI18n.t('preview.mapTitle', { map: this.getMapName(mapType) }, `${this.getMapName(mapType)} Preview`);
        overlay.style.display = 'flex';
        document.querySelectorAll('.map-card').forEach(card => {
            card.classList.toggle('is-selected', card.dataset.mapType === mapType);
        });

        requestAnimationFrame(() => {
            this.resetTexturePreviewView();
        });
    }

    closeTexturePreview() {
        const overlay = document.getElementById('texturePreviewOverlay');
        const stage = document.getElementById('texturePreviewStage');
        if (overlay) overlay.style.display = 'none';
        if (stage) stage.classList.remove('is-dragging');

        this.texturePreview.isOpen = false;
        this.texturePreview.mapType = null;
        this.texturePreview.sourceCanvas = null;
        this.texturePreview.imageRect = null;
        this.texturePreview.isDragging = false;
        this.texturePreview.dragPointerId = null;
    }

    resetTexturePreviewView() {
        this.texturePreview.zoom = 1;
        this.texturePreview.panX = 0;
        this.texturePreview.panY = 0;
        this.drawTexturePreview();
    }

    drawTexturePreview() {
        const canvas = document.getElementById('texturePreviewCanvas');
        const stage = document.getElementById('texturePreviewStage');
        const sourceCanvas = this.texturePreview.sourceCanvas;
        if (!canvas || !stage || !sourceCanvas) return;

        const width = Math.max(1, stage.clientWidth);
        const height = Math.max(1, stage.clientHeight);
        const dpr = window.devicePixelRatio || 1;

        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;

        const ctx = canvas.getContext('2d');
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, height);
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';

        const padding = 36;
        const fitScale = Math.min(
            (width - padding * 2) / sourceCanvas.width,
            (height - padding * 2) / sourceCanvas.height
        );
        this.texturePreview.fitScale = Math.max(0.01, fitScale);

        const scale = this.texturePreview.fitScale * this.texturePreview.zoom;
        const drawWidth = sourceCanvas.width * scale;
        const drawHeight = sourceCanvas.height * scale;
        const x = (width - drawWidth) / 2 + this.texturePreview.panX;
        const y = (height - drawHeight) / 2 + this.texturePreview.panY;

        this.texturePreview.imageRect = { x, y, width: drawWidth, height: drawHeight };

        ctx.save();
        ctx.shadowColor = 'rgba(0, 0, 0, 0.55)';
        ctx.shadowBlur = 22;
        ctx.drawImage(sourceCanvas, x, y, drawWidth, drawHeight);
        ctx.restore();
    }

    handleTexturePreviewWheel(e) {
        if (!this.texturePreview.isOpen || !this.texturePreview.sourceCanvas) return;
        e.preventDefault();

        const point = this.getTexturePreviewPoint(e);
        const oldRect = this.texturePreview.imageRect;
        if (!oldRect) return;

        const oldZoom = this.texturePreview.zoom;
        const zoomFactor = Math.exp(-e.deltaY * 0.0012);
        const newZoom = Math.max(0.2, Math.min(16, oldZoom * zoomFactor));
        if (newZoom === oldZoom) return;

        const relX = (point.x - oldRect.x) / oldRect.width;
        const relY = (point.y - oldRect.y) / oldRect.height;
        const stage = document.getElementById('texturePreviewStage');
        const sourceCanvas = this.texturePreview.sourceCanvas;
        if (!stage || !sourceCanvas) return;

        const stageWidth = stage.clientWidth;
        const stageHeight = stage.clientHeight;
        const newWidth = sourceCanvas.width * this.texturePreview.fitScale * newZoom;
        const newHeight = sourceCanvas.height * this.texturePreview.fitScale * newZoom;

        this.texturePreview.zoom = newZoom;
        this.texturePreview.panX = point.x - relX * newWidth - (stageWidth - newWidth) / 2;
        this.texturePreview.panY = point.y - relY * newHeight - (stageHeight - newHeight) / 2;
        this.drawTexturePreview();
    }

    handleTexturePreviewPointerDown(e) {
        if (!this.texturePreview.isOpen) return;

        const point = this.getTexturePreviewPoint(e);
        if (!this.isPointInsideTexturePreview(point.x, point.y)) {
            this.closeTexturePreview();
            return;
        }

        if (e.button !== 0 && e.button !== 1) return;

        e.preventDefault();
        const stage = document.getElementById('texturePreviewStage');
        if (stage && stage.setPointerCapture) stage.setPointerCapture(e.pointerId);

        this.texturePreview.isDragging = true;
        this.texturePreview.dragPointerId = e.pointerId;
        this.texturePreview.dragStartX = e.clientX;
        this.texturePreview.dragStartY = e.clientY;
        this.texturePreview.dragPanX = this.texturePreview.panX;
        this.texturePreview.dragPanY = this.texturePreview.panY;
        if (stage) stage.classList.add('is-dragging');
    }

    handleTexturePreviewPointerMove(e) {
        if (!this.texturePreview.isDragging || this.texturePreview.dragPointerId !== e.pointerId) return;

        e.preventDefault();
        this.texturePreview.panX = this.texturePreview.dragPanX + (e.clientX - this.texturePreview.dragStartX);
        this.texturePreview.panY = this.texturePreview.dragPanY + (e.clientY - this.texturePreview.dragStartY);
        this.drawTexturePreview();
    }

    endTexturePreviewDrag(e) {
        if (!this.texturePreview.isDragging || this.texturePreview.dragPointerId !== e.pointerId) return;

        const stage = document.getElementById('texturePreviewStage');
        if (stage && stage.releasePointerCapture) stage.releasePointerCapture(e.pointerId);
        if (stage) stage.classList.remove('is-dragging');

        this.texturePreview.isDragging = false;
        this.texturePreview.dragPointerId = null;
    }

    handleTexturePreviewDoubleClick(e) {
        if (!this.texturePreview.isOpen) return;
        e.preventDefault();
        this.resetTexturePreviewView();
    }

    getTexturePreviewPoint(e) {
        const stage = document.getElementById('texturePreviewStage');
        const rect = stage.getBoundingClientRect();
        return {
            x: e.clientX - rect.left,
            y: e.clientY - rect.top
        };
    }

    isPointInsideTexturePreview(x, y) {
        const rect = this.texturePreview.imageRect;
        if (!rect) return false;
        return x >= rect.x && x <= rect.x + rect.width && y >= rect.y && y <= rect.y + rect.height;
    }
	
}

function startApp() {
    window.app = new PBRGenApp();
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startApp, { once: true });
} else {
    startApp();
}
