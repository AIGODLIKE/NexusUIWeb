import * as THREE from '../vendor/three/three.module.js';
import { OrbitControls } from '../vendor/three/examples/jsm/controls/OrbitControls.js';
import { RGBELoader } from '../vendor/three/examples/jsm/loaders/RGBELoader.js';

class Renderer3D {
    constructor(canvas) {
        this.canvas = canvas;

        this.scene = null;
        this.camera = null;
        this.renderer = null;
        this.controls = null;
        this.mesh = null;
        this.meshRoot = null;
        this.material = null;
        this.environmentTexture = null;
        this.environmentBlur = 0;

        this.geometries = {};
        this.textureLoader = new THREE.TextureLoader();
        this.rgbeLoader = new RGBELoader();
        this.redrawLease = {
            active: false,
            pending: false,
            lastSentAt: -1000000,
            ttlMs: 650,
            renewMs: 200,
            fps: 60
        };

        this.maps = {
            diffuse: null,
            normal: null,
            height: null,
            metallic: null,
            roughness: null,
            ao: null
        };

        this.uvRepeat = new THREE.Vector2(1, 1);

        this.init();
        this.animate();
    }

    init() {
        // 1. Scene
        this.scene = new THREE.Scene();
        this.scene.background = new THREE.Color(0x333333);
        this.scene.backgroundBlurriness = this.environmentBlur;

        // 2. Camera
        const fov = 45;
        const width = Math.max(1, this.canvas.clientWidth);
        const height = Math.max(1, this.canvas.clientHeight);
        const aspect = width / height;
        const near = 0.1;
        const far = 100;
        this.camera = new THREE.PerspectiveCamera(fov, aspect, near, far);
        this.camera.position.set(0, 1.5, 3);

        // 3. Renderer
        this.renderer = new THREE.WebGLRenderer({
            canvas: this.canvas,
            antialias: true,
            alpha: false
        });
        this.renderer.setSize(width, height, false);
        this.renderer.setPixelRatio(window.devicePixelRatio);
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.0;
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;

        // 4. Controls
        this.controls = new OrbitControls(this.camera, this.canvas);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.05;

        // 5. Material
        this.material = new THREE.MeshStandardMaterial({
            color: 0xffffff,
            roughness: 0.5,
            metalness: 0.0,
            side: THREE.DoubleSide
        });

        // 6. State
        this.currentMeshType = 'cube';
        this.subdivisionLevel = 128; // Default higher for better displacement

        // 7. Initial Mesh
        this.setMesh('cube');

        // 8. Lighting (Fallback if HDR fails or initially)
        const ambientLight = new THREE.AmbientLight(0xffffff, 0.2);
        this.scene.add(ambientLight);

        const dirLight = new THREE.DirectionalLight(0xffffff, 1.0);
        dirLight.position.set(5, 5, 5);
        this.scene.add(dirLight);

        // 9. Initial Environment arrives through the Nexus resource bridge.
        this.reportDiagnostic(
            this.t('diagnostic.hdr', {}, 'HDR'),
            this.t('renderer.hdrWaiting', {}, 'Waiting for the resource bridge to load the environment HDR.'),
            'info'
        );

        // 10. Resize Observer
        const resizeObserver = new ResizeObserver(() => {
            this.resize();
        });
        resizeObserver.observe(this.canvas);

        // 11. View and HDR controls
        this.controls.enablePan = true;
        this.controls.mouseButtons = {
            ...this.controls.mouseButtons,
            MIDDLE: THREE.MOUSE.PAN,
            RIGHT: null
        };
        this.envRotation = 0;
        this.isRightDragging = false;
        this.lastMouseX = 0;

        this.canvas.addEventListener('mousedown', (e) => {
            if (e.button === 2) { // Right button
                this.isRightDragging = true;
                this.lastMouseX = e.clientX;
            }
        });

        this.canvas.addEventListener('mousemove', (e) => {
            if (this.isRightDragging) {
                const deltaX = e.clientX - this.lastMouseX;
                this.lastMouseX = e.clientX;
                this.envRotation += deltaX * 0.005; // Sensitivity
                this.updateEnvRotation();
            }
        });

        this.canvas.addEventListener('mouseup', (e) => {
            if (e.button === 2) {
                this.isRightDragging = false;
            }
        });

        this.canvas.addEventListener('mouseleave', () => {
            this.isRightDragging = false;
        });

        // Prevent context menu on right-click
        this.canvas.addEventListener('contextmenu', (e) => e.preventDefault());
    }

    updateEnvRotation() {
        if (this.scene.background && this.scene.background.isTexture) {
            // We rotate by changing scene.backgroundRotation (Three.js r152+)
            // Or manually update texture offset/rotation for equirectangular maps
            this.scene.backgroundRotation.y = this.envRotation;
            this.scene.environmentRotation.y = this.envRotation;
        }
    }

    reportDiagnostic(area, message, level = 'info') {
        if (window.TextureStudioDiagnostics && typeof window.TextureStudioDiagnostics.report === 'function') {
            window.TextureStudioDiagnostics.report(area, message, level);
        }
    }

    t(key, values = {}, fallback = key) {
        const i18n = window.TextureStudioI18n;
        return i18n && typeof i18n.t === 'function' ? i18n.t(key, values, fallback) : fallback;
    }

    applyI18n() {
        if (!this.environmentTexture) {
            this.reportDiagnostic(
                this.t('diagnostic.hdr', {}, 'HDR'),
                this.t('renderer.hdrWaiting', {}, 'Waiting for the resource bridge to load the environment HDR.'),
                'info'
            );
        }
    }

    clearMesh() {
        if (this.meshRoot) {
            this.scene.remove(this.meshRoot);
            this.meshRoot.traverse((node) => {
                if (node.isMesh && node.geometry) {
                    node.geometry.dispose();
                }
            });
            this.meshRoot = null;
            this.mesh = null;
            return;
        }
        if (this.mesh) {
            this.scene.remove(this.mesh);
            if (this.mesh.geometry) this.mesh.geometry.dispose();
            this.mesh = null;
        }
    }

    setMesh(type, options = {}) {
        const shouldFrame = options.frame !== false;
        this.clearMesh();

        this.currentMeshType = type;
        let geometry;
        const seg = this.subdivisionLevel;

        switch (type) {
            case 'sphere':
                geometry = new THREE.SphereGeometry(1, seg, seg);
                break;
            case 'cube':
                geometry = new THREE.BoxGeometry(1.5, 1.5, 1.5, seg, seg, seg);
                break;
            case 'plane':
                geometry = new THREE.PlaneGeometry(2, 2, seg, seg);
                geometry.rotateX(-Math.PI / 2); // Lay flat
                break;
            case 'cylinder':
                geometry = new THREE.CylinderGeometry(1, 1, 2, seg, seg);
                break;
            default:
                geometry = new THREE.SphereGeometry(1, seg, seg);
        }

        this.mesh = new THREE.Mesh(geometry, this.material);
        this.scene.add(this.mesh);
        if (shouldFrame) {
            this.frameObject(this.mesh);
        }
    }

    loadMeshBuffer(resourceRef, buffer, item = {}) {
        const geometry = this.importMeshGeometry(resourceRef, buffer);
        this.clearMesh();

        const mesh = new THREE.Mesh(geometry, this.material);
        this.applyObjectMatrix(mesh, geometry.userData.objectMatrix);

        const root = new THREE.Group();
        root.rotation.x = -Math.PI / 2;
        root.add(mesh);

        this.mesh = mesh;
        this.meshRoot = root;
        this.currentMeshType = 'blender';
        this.scene.add(root);
        this.frameObject(root);

        const objectName = item && item.objectName
            ? item.objectName
            : this.t('renderer.currentObject', {}, 'Current object');
        const triangles = item && item.triangleCount
            ? this.t('renderer.triangles', { count: item.triangleCount }, `, ${item.triangleCount} triangles`)
            : '';
        this.reportDiagnostic(
            this.t('diagnostic.mesh', {}, 'Mesh'),
            this.t('renderer.meshLoaded', { name: objectName, triangles }, `Loaded: ${objectName}${triangles}`),
            'info'
        );
        return { geometry };
    }

    importMeshGeometry(resourceRef, buffer) {
        if (!(buffer instanceof ArrayBuffer)) {
            throw new TypeError(this.t('renderer.error.notArrayBuffer', {}, 'The mesh resource is not an ArrayBuffer.'));
        }
        if (!resourceRef || resourceRef.kind !== 'mesh') {
            throw new TypeError(this.t('renderer.error.notMesh', {}, 'The resource is not a mesh.'));
        }
        const meta = resourceRef.meshMeta;
        if (!meta || meta.encoding !== 'float32-planar' || meta.byteOrder !== 'little') {
            throw new TypeError(this.t('renderer.error.metadataMismatch', {}, 'The mesh metadata does not match.'));
        }

        const positionSpec = this.meshArraySpec(meta, 'position', 3, buffer);
        const normalSpec = this.meshArraySpec(meta, 'normal', 3, buffer);
        const uvSpec = this.meshArraySpec(meta, 'uv', 2, buffer);
        const arrayBytes = this.validateMeshLayout([positionSpec, normalSpec, uvSpec], buffer.byteLength);
        if (positionSpec.count !== normalSpec.count || positionSpec.count !== uvSpec.count) {
            throw new TypeError(this.t('renderer.error.attributeCount', {}, 'The position, normal, and UV counts do not match.'));
        }
        this.validateMeshPayloadBytes(resourceRef.byteLength, buffer.byteLength, arrayBytes);

        const positions = this.meshViewFromSpec(buffer, positionSpec);
        const normals = this.meshViewFromSpec(buffer, normalSpec);
        const uvs = this.meshViewFromSpec(buffer, uvSpec);
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
        geometry.setAttribute('normal', new THREE.BufferAttribute(normals, 3));
        geometry.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
        geometry.userData.objectMatrix = this.matrix16(meta.objectMatrix);
        geometry.computeBoundingBox();
        geometry.computeBoundingSphere();
        return geometry;
    }

    meshArraySpec(meta, name, components, buffer) {
        if (!Array.isArray(meta.arrays)) {
            throw new TypeError(this.t('renderer.error.arrayMetadata', {}, 'The mesh array metadata is invalid.'));
        }
        const spec = meta.arrays.find((item) => item && item.name === name);
        if (!spec) {
            throw new TypeError(this.t('renderer.error.arrayMissing', { name }, `The ${name} array is missing.`));
        }
        const { byteOffset, byteLength, count } = spec;
        if (spec.dtype !== 'float32' || spec.components !== components) {
            throw new TypeError(this.t('renderer.error.arrayFormat', { name }, `The ${name} array format is invalid.`));
        }
        if (!this.positiveInteger(count) || !this.nonNegativeInteger(byteOffset) || !this.positiveInteger(byteLength)) {
            throw new TypeError(this.t('renderer.error.arrayRange', { name }, `The ${name} array range is invalid.`));
        }
        if (byteOffset % Float32Array.BYTES_PER_ELEMENT !== 0 || byteLength % Float32Array.BYTES_PER_ELEMENT !== 0) {
            throw new TypeError(this.t('renderer.error.arrayAlignment', { name }, `The ${name} array is not float32-aligned.`));
        }
        if (byteOffset + byteLength > buffer.byteLength) {
            throw new RangeError(this.t('renderer.error.arrayBounds', { name }, `The ${name} array is out of bounds.`));
        }
        if (count * components * Float32Array.BYTES_PER_ELEMENT !== byteLength) {
            throw new TypeError(this.t('renderer.error.arrayLength', { name }, `The ${name} array length does not match.`));
        }
        return spec;
    }

    meshViewFromSpec(buffer, spec) {
        return new Float32Array(buffer, spec.byteOffset, spec.byteLength / Float32Array.BYTES_PER_ELEMENT);
    }

    validateMeshPayloadBytes(declaredByteLength, bufferByteLength, arrayBytes) {
        if (!this.positiveInteger(declaredByteLength)) {
            throw new TypeError(this.t('renderer.error.byteLengthInvalid', {}, 'The declared resource byte length is invalid.'));
        }
        if (declaredByteLength !== bufferByteLength || arrayBytes !== bufferByteLength) {
            throw new TypeError(this.t('renderer.error.byteLengthMismatch', {}, 'The mesh resource byte lengths do not match.'));
        }
    }

    validateMeshLayout(specs, bufferByteLength) {
        let expectedOffset = 0;
        specs.forEach((spec) => {
            if (spec.byteOffset !== expectedOffset) {
                throw new TypeError(this.t('renderer.error.layoutGap', {}, 'The mesh array layout is not contiguous.'));
            }
            expectedOffset += spec.byteLength;
        });
        if (expectedOffset !== bufferByteLength) {
            throw new TypeError(this.t('renderer.error.layoutIncomplete', {}, 'The mesh arrays do not cover the complete resource.'));
        }
        return expectedOffset;
    }

    matrix16(value) {
        if (!Array.isArray(value) || value.length !== 16) {
            return null;
        }
        const matrix = value.map(Number);
        return matrix.every(Number.isFinite) ? matrix : null;
    }

    applyObjectMatrix(mesh, matrix) {
        if (!matrix) {
            return;
        }
        mesh.applyMatrix4(new THREE.Matrix4().set(...matrix));
    }

    frameObject(object) {
        object.updateMatrixWorld(true);
        const box = new THREE.Box3().setFromObject(object);
        if (box.isEmpty()) {
            return;
        }
        const sphere = box.getBoundingSphere(new THREE.Sphere());
        const radius = Math.max(sphere.radius, 0.5);
        const aspect = Number.isFinite(this.camera.aspect) && this.camera.aspect > 0 ? this.camera.aspect : 1;
        const halfVFov = THREE.MathUtils.degToRad(this.camera.fov) / 2;
        const halfHFov = Math.atan(Math.tan(halfVFov) * aspect);
        const limitingHalfFov = Math.min(halfVFov, halfHFov);
        const distance = radius / Math.sin(Math.max(limitingHalfFov, 0.01));
        const direction = new THREE.Vector3(1, 0.7, 1).normalize();
        const near = Math.max(distance / 1000, 0.001);
        const far = Math.max(distance * 10, radius * 20, 100);
        if (this.controls) {
            const wasDamping = this.controls.enableDamping;
            this.controls.enableDamping = false;
            this.controls.update();
            this.controls.target.copy(sphere.center);
            this.camera.position.copy(sphere.center).addScaledVector(direction, distance * 1.35);
            this.camera.near = near;
            this.camera.far = far;
            this.camera.updateProjectionMatrix();
            this.controls.update();
            this.controls.enableDamping = wasDamping;
            return;
        }
        this.camera.position.copy(sphere.center).addScaledVector(direction, distance * 1.35);
        this.camera.lookAt(sphere.center);
        this.camera.near = near;
        this.camera.far = far;
        this.camera.updateProjectionMatrix();
    }

    positiveInteger(value) {
        return Number.isInteger(value) && value > 0;
    }

    nonNegativeInteger(value) {
        return Number.isInteger(value) && value >= 0;
    }

    setSubdivision(level) {
        const parsed = Number.parseInt(level, 10);
        if (!Number.isFinite(parsed) || parsed < 1) {
            return;
        }
        this.subdivisionLevel = parsed;
        if (this.currentMeshType !== 'blender') {
            this.setMesh(this.currentMeshType, { frame: false });
        }
    }

    applyHDRTexture(texture) {
        texture.mapping = THREE.EquirectangularReflectionMapping;
        const previousTexture = this.environmentTexture;
        this.environmentTexture = texture;
        this.scene.environment = texture;
        this.scene.background = texture;
        this.scene.backgroundBlurriness = this.environmentBlur;
        if (previousTexture && previousTexture !== texture) {
            previousTexture.dispose();
        }
        this.reportDiagnostic(this.t('diagnostic.hdr', {}, 'HDR'), '');
    }

    setEnvironmentBlur(value) {
        const number = Number.parseFloat(value);
        const uiBlur = Number.isFinite(number) ? Math.min(1, Math.max(0, number)) : 0;
        const blur = Math.pow(uiBlur, 2.5);
        this.environmentBlur = blur;
        if (this.scene) {
            this.scene.backgroundBlurriness = blur;
        }
    }

    orientHDRData(data, width, height, options = {}) {
        const flipX = options.flipX === true;
        const flipY = options.flipY !== false;
        if (!flipX && !flipY) {
            return data;
        }

        const channels = 4;
        const oriented = new data.constructor(data.length);
        for (let y = 0; y < height; y += 1) {
            const sourceY = flipY ? height - 1 - y : y;
            for (let x = 0; x < width; x += 1) {
                const sourceX = flipX ? width - 1 - x : x;
                const sourceOffset = (sourceY * width + sourceX) * channels;
                const targetOffset = (y * width + x) * channels;
                oriented[targetOffset] = data[sourceOffset];
                oriented[targetOffset + 1] = data[sourceOffset + 1];
                oriented[targetOffset + 2] = data[sourceOffset + 2];
                oriented[targetOffset + 3] = data[sourceOffset + 3];
            }
        }
        return oriented;
    }

    async loadHDRBuffer(buffer, label, options = {}) {
        const name = label || 'HDR';
        this.reportDiagnostic(
            this.t('diagnostic.hdr', {}, 'HDR'),
            this.t('renderer.hdrParsing', { name }, `Parsing HDR: ${name}`)
        );
        try {
            const texData = this.rgbeLoader.parse(buffer);
            const texture = new THREE.DataTexture();
            texture.image.width = texData.width;
            texture.image.height = texData.height;
            texture.image.data = this.orientHDRData(texData.data, texData.width, texData.height, options);
            texture.wrapS = texData.wrapS !== undefined ? texData.wrapS : THREE.ClampToEdgeWrapping;
            texture.wrapT = texData.wrapT !== undefined ? texData.wrapT : THREE.ClampToEdgeWrapping;
            texture.magFilter = texData.magFilter !== undefined ? texData.magFilter : THREE.LinearFilter;
            texture.minFilter = texData.minFilter !== undefined ? texData.minFilter : THREE.LinearFilter;
            texture.anisotropy = texData.anisotropy !== undefined ? texData.anisotropy : 1;
            texture.colorSpace = texData.colorSpace !== undefined ? texData.colorSpace : THREE.LinearSRGBColorSpace;
            texture.flipY = false;
            if (texData.format !== undefined) texture.format = texData.format;
            if (texData.type !== undefined) texture.type = texData.type;
            texture.generateMipmaps = texData.generateMipmaps !== undefined ? texData.generateMipmaps : false;
            texture.needsUpdate = true;
            this.applyHDRTexture(texture);
        } catch (err) {
            console.error('[Renderer3D] Failed to parse HDR:', err);
            const message = err && err.message ? err.message : String(err || 'unknown');
            this.reportDiagnostic(
                this.t('diagnostic.hdr', {}, 'HDR'),
                this.t('renderer.hdrParseFailed', { error: message }, `Failed to parse HDR: ${message}`),
                'error'
            );
            throw err;
        }
    }

    materialTextureSlots() {
        return ['map', 'normalMap', 'displacementMap', 'metalnessMap', 'roughnessMap', 'aoMap'];
    }

    replaceMaterialTexture(slots, texture) {
        const previousTextures = new Set();
        slots.forEach((slot) => {
            if (this.material[slot]) {
                previousTextures.add(this.material[slot]);
            }
            this.material[slot] = texture;
        });
        previousTextures.forEach((previousTexture) => {
            if (previousTexture !== texture && !this.materialTextureSlots().some((slot) => this.material[slot] === previousTexture)) {
                previousTexture.dispose();
            }
        });
    }

    disposeMaterialTextures() {
        const textures = new Set();
        this.materialTextureSlots().forEach((slot) => {
            if (this.material[slot]) {
                textures.add(this.material[slot]);
                this.material[slot] = null;
            }
        });
        textures.forEach((texture) => texture.dispose());
    }

    setMaterial(type, canvas) {
        const slotsByType = {
            diffuse: ['map'],
            normal: ['normalMap'],
            height: ['displacementMap'],
            metallic: ['metalnessMap'],
            roughness: ['roughnessMap'],
            ao: ['aoMap'],
            combined: ['aoMap', 'roughnessMap', 'metalnessMap']
        };
        const slots = slotsByType[type];
        if (!slots) return;

        const texture = new THREE.CanvasTexture(canvas);
        texture.colorSpace = (type === 'diffuse') ? THREE.SRGBColorSpace : THREE.NoColorSpace;
        texture.wrapS = THREE.RepeatWrapping;
        texture.wrapT = THREE.RepeatWrapping;
        texture.repeat.copy(this.uvRepeat);
        this.replaceMaterialTexture(slots, texture);

        // Update material
        switch (type) {
            case 'diffuse':
                this.material.needsUpdate = true;
                break;
            case 'normal':
                this.material.normalScale.set(1, 1); // Can be adjusted
                this.material.needsUpdate = true;
                break;
            case 'height':
                this.material.needsUpdate = true;
                break;
            case 'metallic':
                this.material.metalness = 1.0; // Needs to be 1 to let map control it
                this.material.needsUpdate = true;
                break;
            case 'roughness':
                this.material.roughness = 1.0; // Needs to be 1 to let map control it
                this.material.needsUpdate = true;
                break;
            case 'ao':
                this.material.aoMapIntensity = 1.0;
                this.material.needsUpdate = true;
                break;
            case 'combined':
                // ORM map: R=AO, G=Roughness, B=Metalness
                // Three.js StandardMaterial reads these channels automatically from these maps
                this.material.aoMapIntensity = 1.0;
                this.material.roughness = 1.0;
                this.material.metalness = 1.0;

                this.material.needsUpdate = true;
                break;
        }
    }

    resetMaterial() {
        this.disposeMaterialTextures();

        this.material.color.setHex(0xffffff);
        this.material.roughness = 0.5;
        this.material.metalness = 0.0;
        this.material.normalScale.set(1, 1);
        this.material.displacementScale = 0;
        this.material.aoMapIntensity = 1.0;

        // Reset UV
        this.uvRepeat.set(1, 1);

        this.material.needsUpdate = true;
    }

    setUVRepeat(u, v) {
        this.uvRepeat.set(u, v);

        if (!this.material) return;

        ['map', 'normalMap', 'displacementMap', 'metalnessMap', 'roughnessMap', 'aoMap'].forEach(mapName => {
            if (this.material[mapName]) {
                this.material[mapName].repeat.copy(this.uvRepeat);
                this.material[mapName].needsUpdate = true;
            }
        });

        this.material.needsUpdate = true;
    }

    setDisplacementScale(scale) {
        if (this.material) {
            this.material.displacementScale = scale;
            this.material.needsUpdate = true;
        }
    }

    resize() {
        const width = this.canvas.clientWidth;
        const height = this.canvas.clientHeight;
        if (width <= 0 || height <= 0) {
            return;
        }

        if (this.canvas.width !== width || this.canvas.height !== height) {
            this.renderer.setSize(width, height, false);
            this.camera.aspect = width / height;
            this.camera.updateProjectionMatrix();
        }
    }

    animate() {
        requestAnimationFrame(() => this.animate());
        let controlsChanged = false;
        if (this.controls) {
            controlsChanged = this.controls.update();
        }
        this.updateAnimationRedrawLease(controlsChanged);

        if (this.renderer && this.scene && this.camera) {
            this.renderer.render(this.scene, this.camera);
        }
    }

    updateAnimationRedrawLease(changed) {
        if (!changed || this.redrawLease.pending) {
            return;
        }
        const now = window.performance && typeof window.performance.now === 'function'
            ? window.performance.now()
            : Date.now();
        if (now - this.redrawLease.lastSentAt < this.redrawLease.renewMs) {
            return;
        }
        const bridge = window.TextureStudioBridge;
        if (!bridge || typeof bridge.requestAnimationRedrawLease !== 'function') {
            return;
        }
        this.redrawLease.pending = true;
        this.redrawLease.lastSentAt = now;
        bridge.requestAnimationRedrawLease({
            ttlMs: this.redrawLease.ttlMs,
            fps: this.redrawLease.fps
        }).then((result) => {
            this.redrawLease.active = Boolean(result && result.active);
        }).catch(() => {
            this.redrawLease.active = false;
        }).finally(() => {
            this.redrawLease.pending = false;
        });
    }
}

// Expose to window for app.js
window.Renderer3D = Renderer3D;
