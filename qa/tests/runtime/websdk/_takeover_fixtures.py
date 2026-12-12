"""Shared Node-script assembly for page takeover behavior tests."""

from __future__ import annotations

import json
import textwrap

__all__ = ["_DOM_EVENT_HARNESS", "_node_takeover_script"]


_DOM_EVENT_HARNESS = textwrap.dedent(
    """
    function installDomHarness(nodeProto) {
      function initListeners(node) {
        if (!node.__listeners) {
          node.__listeners = [];
          node.__onclickSlot = null;
        }
      }

      if (!Object.prototype.hasOwnProperty.call(nodeProto, 'onclick')) {
        Object.defineProperty(nodeProto, 'onclick', {
          configurable: true,
          get() { return this.__onclickSlot ? this.__onclickSlot.fn : null; },
          set(fn) {
            initListeners(this);
            if (typeof fn === 'function') {
              if (this.__onclickSlot) {
                this.__onclickSlot.fn = fn;
              } else {
                const slot = { type: 'click', capture: false, fn: fn, isOnclick: true };
                this.__onclickSlot = slot;
                this.__listeners.push(slot);
              }
            } else if (this.__onclickSlot) {
              const idx = this.__listeners.indexOf(this.__onclickSlot);
              if (idx >= 0) { this.__listeners.splice(idx, 1); }
              this.__onclickSlot = null;
            }
          }
        });
      }

      nodeProto.addEventListener = function (type, fn, options) {
        initListeners(this);
        const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
        if (!this.__listeners.some((entry) => !entry.isOnclick && entry.type === type && entry.fn === fn && entry.capture === capture)) {
          this.__listeners.push({ type: type, fn: fn, capture: capture, isOnclick: false });
        }
      };

      nodeProto.removeEventListener = function (type, fn, options) {
        initListeners(this);
        const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
        const idx = this.__listeners.findIndex((entry) => !entry.isOnclick && entry.type === type && entry.fn === fn && entry.capture === capture);
        if (idx >= 0) { this.__listeners.splice(idx, 1); }
      };

      nodeProto.appendChild = function (child) {
        child.parentNode = this;
        return child;
      };
    }

    function buildFullPath(target, doc, win) {
      const path = [];
      let node = target;
      while (node) {
        path.push(node);
        if (node.parentNode) { node = node.parentNode; }
        else if (node.host) { node = node.host; }
        else { break; }
      }
      if (path[path.length - 1] === doc && win) { path.push(win); }
      return path;
    }

    function retargetedPath(fullPath, listenerNode) {
      // Closed shadow roots hide internal nodes from outer listeners.
      const closedShadow = fullPath.find((n) => n && n.__shadowMode === 'closed');
      if (!closedShadow) { return fullPath.slice(); }
      const shadowIdx = fullPath.indexOf(closedShadow);
      const listenerIdx = fullPath.indexOf(listenerNode);
      if (listenerIdx >= 0 && listenerIdx <= shadowIdx) { return fullPath.slice(); }
      return fullPath.slice(shadowIdx + 1);
    }

    function dispatchDomEvent(target, event, doc, win) {
      const fullPath = buildFullPath(target, doc, win);
      event.target = target;
      let stopped = false;
      let immediateStopped = false;
      const origStop = event.stopPropagation;
      const origStopImm = event.stopImmediatePropagation;
      event.stopPropagation = function () {
        stopped = true;
        return origStop ? origStop.apply(this, arguments) : undefined;
      };
      event.stopImmediatePropagation = function () {
        stopped = true;
        immediateStopped = true;
        return origStopImm ? origStopImm.apply(this, arguments) : undefined;
      };
      event.composedPath = function () { return retargetedPath(fullPath, event.currentTarget); };

      function invokeNode(node, phase) {
        if (!node || !node.__listeners) { return; }
        event.currentTarget = node;
        event.eventPhase = phase;
        const visible = retargetedPath(fullPath, node);
        event.target = visible[0] || target;
        const snapshot = node.__listeners.slice();
        for (const entry of snapshot) {
          if (immediateStopped) { break; }
          if (entry.type !== event.type) { continue; }
          if (phase === 1 && !entry.capture) { continue; }
          if (phase === 3 && entry.capture) { continue; }
          if (!node.__listeners.includes(entry)) { continue; }
          const ret = entry.fn.call(node, event);
          if (entry.isOnclick && ret === false) { event.preventDefault(); }
        }
      }

      for (let i = fullPath.length - 1; i >= 1 && !stopped; i -= 1) { invokeNode(fullPath[i], 1); }
      if (!stopped) { invokeNode(fullPath[0], 2); }
      if (event.bubbles) {
        for (let i = 1; i < fullPath.length && !stopped; i += 1) { invokeNode(fullPath[i], 3); }
      }
      event.eventPhase = 0;
      event.currentTarget = null;
      return !event.defaultPrevented;
    }
    """
)


def _node_takeover_script(*, takeover_source: str, behavior_tests: str) -> str:
    header = textwrap.dedent(
        f"""
        const assert = require('assert');
        const takeoverSource = {json.dumps(takeover_source)};
        """
    )
    return header + _DOM_EVENT_HARNESS + behavior_tests
