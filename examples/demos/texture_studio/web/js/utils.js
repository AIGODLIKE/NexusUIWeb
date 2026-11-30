// ========================================
// Utility Functions
// ========================================

const Utils = {
    _diagnostics: new Map(),

    reportDiagnostic(area, message, level = 'info') {
        const diagnostics = document.getElementById('rendererDiagnostics');
        if (!diagnostics) return;

        if (!message) {
            this._diagnostics.delete(area);
        } else {
            this._diagnostics.set(area, { message, level });
        }

        const entries = Array.from(this._diagnostics.entries());
        diagnostics.hidden = entries.length === 0;
        diagnostics.classList.toggle('has-error', entries.some(([, item]) => item.level === 'error'));
        const separator = window.TextureStudioI18n
            ? window.TextureStudioI18n.t('diagnostic.separator', {}, ': ')
            : ': ';
        diagnostics.textContent = entries
            .map(([name, item]) => `${name}${separator}${item.message}`)
            .join('\n');
    },

    // 显示Toast通知
    showToast(message, type = 'success') {
        const toast = document.getElementById('toast');
        toast.textContent = message;
        toast.className = `toast ${type}`;
        toast.classList.add('show');

        setTimeout(() => {
            toast.classList.remove('show');
        }, 3000);
    },

    // 显示/隐藏加载动画
    showLoading(show, text = 'Processing…') {
        const overlay = document.getElementById('loadingOverlay');
        const loadingText = document.getElementById('loadingText');

        if (show) {
            loadingText.textContent = text;
            overlay.style.display = 'flex';
        } else {
            overlay.style.display = 'none';
        }
    },

    // 调整图片大小
    resizeImage(image, maxWidth = 2048, maxHeight = 2048) {
        let width = image.width;
        let height = image.height;

        // 计算缩放比例
        const scale = Math.min(
            maxWidth / width,
            maxHeight / height,
            1 // 不放大
        );

        width = Math.max(1, Math.floor(width * scale));
        height = Math.max(1, Math.floor(height * scale));

        // 创建canvas
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;

        const ctx = canvas.getContext('2d');
        ctx.drawImage(image, 0, 0, width, height);

        return canvas;
    },

    // 格式化时间
    formatTime(ms) {
        if (ms < 1000) return `${ms.toFixed(1)}ms`;
        return `${(ms / 1000).toFixed(1)}s`;
    },

    // 防抖函数
    debounce(func, wait) {
        let timeout;
        return function executedFunction(...args) {
            const later = () => {
                clearTimeout(timeout);
                func(...args);
            };
            clearTimeout(timeout);
            timeout = setTimeout(later, wait);
        };
    },

    // 检测WebGL支持
    checkWebGLSupport() {
        try {
            const canvas = document.createElement('canvas');
            const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
            return !!gl;
        } catch (e) {
            return false;
        }
    },

    // INTENTIONAL_KEEP: Paired color conversion helpers for manual demo experiments.
    color: {
        // RGB to HSL
        rgbToHsl(r, g, b) {
            r /= 255;
            g /= 255;
            b /= 255;

            const max = Math.max(r, g, b);
            const min = Math.min(r, g, b);
            let h, s, l = (max + min) / 2;

            if (max === min) {
                h = s = 0;
            } else {
                const d = max - min;
                s = l > 0.5 ? d / (2 - max - min) : d / (max + min);

                switch (max) {
                    case r: h = ((g - b) / d + (g < b ? 6 : 0)) / 6; break;
                    case g: h = ((b - r) / d + 2) / 6; break;
                    case b: h = ((r - g) / d + 4) / 6; break;
                }
            }

            return [h * 360, s * 100, l * 100];
        },

        // HSL to RGB
        hslToRgb(h, s, l) {
            h /= 360;
            s /= 100;
            l /= 100;

            let r, g, b;

            if (s === 0) {
                r = g = b = l;
            } else {
                const hue2rgb = (p, q, t) => {
                    if (t < 0) t += 1;
                    if (t > 1) t -= 1;
                    if (t < 1 / 6) return p + (q - p) * 6 * t;
                    if (t < 1 / 2) return q;
                    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
                    return p;
                };

                const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
                const p = 2 * l - q;

                r = hue2rgb(p, q, h + 1 / 3);
                g = hue2rgb(p, q, h);
                b = hue2rgb(p, q, h - 1 / 3);
            }

            return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
        }
    }
};

// Export
if (typeof window !== 'undefined') {
    window.TextureStudioDiagnostics = {
        report(area, message, level = 'info') {
            Utils.reportDiagnostic(area, message, level);
        }
    };
}

if (typeof module !== 'undefined' && module.exports) {
    module.exports = Utils;
}
