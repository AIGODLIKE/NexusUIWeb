#!/usr/bin/env python3
"""Nexus UI Web environment checker (read-only, no network).

Reports three facts as JSON for an AI agent to consume:
  1. installed Blender versions and their extension directories;
  2. local framework copies (nexus_web/) with versions and kinds;
  3. runtime component status (ready / missing / broken).

Exit code 0 means the report was produced (it may still describe problems);
exit code 2 means the checker itself failed. Requires only Python 3.8+ stdlib.
"""

import ast
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

RUNTIME_DIR_NAME = "Nexus UI Web"
HOME_ENV = "NEXUS_WEB_UI_HOME"

_VERSION_RE = re.compile(r'WEB_VERSION_TEXT\s*(?::[^=]+)?=\s*"([0-9]+)\.([0-9]+)\.([0-9]+)"')
_PACKAGE_ID_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?")
_POINTER_SCHEMA_VERSION = 1


def _minimum_blender_version():
    return (5, 0)


def _safe_iterdir(path):
    try:
        return sorted(path.iterdir())
    except OSError:
        return ()


def _dedupe_key(path):
    # Windows paths are case-insensitive; normcase is a no-op elsewhere.
    return os.path.normcase(str(path.resolve()))


def _json_out(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _fail(message):
    _json_out({"schema": 1, "tool": "nexus-web-check-env", "error": message})
    sys.exit(2)


def _blender_config_root():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Blender"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Blender Foundation" / "Blender"
    return Path.home() / ".config" / "blender"


def _runtime_root():
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / RUNTIME_DIR_NAME
    if sys.platform.startswith("win"):
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / RUNTIME_DIR_NAME
    return Path.home() / ".local" / "share" / RUNTIME_DIR_NAME


def _platform_slug():
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return "macos-arm64" if machine in {"arm64", "aarch64"} else None
    if sys.platform.startswith("win"):
        return "windows-x64" if machine in {"amd64", "x86_64"} else None
    return None


def _parse_version_dir(name):
    parts = name.split(".")
    if len(parts) < 2:
        return None
    try:
        return (int(parts[0]), int(parts[1]))
    except ValueError:
        return None


def _read_framework_version(package_dir):
    version_file = package_dir / "identity" / "_release_version.py"
    try:
        text = version_file.read_text(encoding="utf-8")
    except OSError:
        return None
    match = _VERSION_RE.search(text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def _read_build_declaration(package_dir, version):
    record = package_dir / "identity" / "_provider_build.py"
    if not record.exists():
        return {
            "status": "legacy_unproven",
            "generation": _read_legacy_generation(package_dir, version),
            "content_verified": False,
        }
    try:
        fields = {}
        for node in ast.parse(record.read_bytes()).body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                raise ValueError("The identity record contains a non-literal value")
            name = node.targets[0].id
            if name in fields:
                raise ValueError("The identity record contains a duplicate field")
            fields[name] = ast.literal_eval(node.value)
        if set(fields) != {"FORMAT_VERSION", "RELEASE_VERSION", "COMPATIBILITY_GENERATION", "CONTENT_SHA256"}:
            raise ValueError("The identity record is missing fields or contains unknown fields")
        generation = fields["COMPATIBILITY_GENERATION"]
        fingerprint = fields["CONTENT_SHA256"]
        if type(fields["FORMAT_VERSION"]) is not int or fields["FORMAT_VERSION"] != 1:
            raise ValueError("Unknown identity format")
        if type(generation) is not int or generation <= 2:
            raise ValueError("Invalid compatibility generation")
        if version is None or fields["RELEASE_VERSION"] != ".".join(str(part) for part in version):
            raise ValueError("The identity does not match the framework version projection")
        if not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("Invalid content fingerprint")
        return {
            "status": "declared",
            "generation": generation,
            "content_sha256": fingerprint,
            "format": 1,
            "content_verified": False,
        }
    except (OSError, SyntaxError, ValueError, TypeError) as exc:
        return {"status": "invalid", "generation": None, "content_verified": False, "reason": str(exc)}


def _read_legacy_generation(package_dir, version):
    # Known pre-identity records used one of these top-level literal constants.
    # This is source-selection metadata, not proof of content or a live owner.
    if version is None or version > (0, 1, 1):
        return None
    names = {"_COMPATIBILITY_GENERATION", "_PROVIDER_PRIORITY"}
    values = []
    try:
        for node in ast.parse((package_dir / "provider" / "registry.py").read_bytes()).body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                target, value = node.target, node.value
            else:
                continue
            if isinstance(target, ast.Name) and target.id in names:
                values.append(ast.literal_eval(value))
    except (OSError, SyntaxError, ValueError, TypeError):
        return None
    if len(values) == 1 and type(values[0]) is int and 0 <= values[0] <= 2:
        return values[0]
    return None


def _classify_copy(package_dir, blender_installs):
    parent = package_dir.parent
    in_blender = False
    location = None
    for install in blender_installs:
        extensions_dir = Path(install["extensions_dir"])
        try:
            package_dir.relative_to(extensions_dir)
        except ValueError:
            continue
        in_blender = True
        rel = package_dir.relative_to(extensions_dir)
        location = f"blender-{install['version']}: {'/'.join(rel.parts[:-1])}"
        break
    is_repo = (parent / "blender_manifest.toml").is_file() and (parent / "docs").is_dir() and (parent / "qa").is_dir()
    return {
        "path": str(package_dir),
        "version": None,
        "role": "framework_copy_source",
        "kind": "extension" if in_blender else ("repo" if is_repo else "loose"),
        "location": location or ("repo checkout" if is_repo else "loose folder"),
        "is_repo_checkout": is_repo,
        "has_install_entry": (package_dir / "runtime_downloader" / "__main__.py").is_file(),
    }


def _probe_copy(package_dir, blender_installs, seen, aliases, real_keys):
    if not (package_dir / "__init__.py").is_file() or not (package_dir / "py.typed").is_file():
        return None
    real_key = _dedupe_key(package_dir)
    entry = _classify_copy(package_dir, blender_installs)
    entry["via_symlink"] = package_dir.is_symlink() or real_key != os.path.normcase(str(package_dir))
    if real_key in seen:
        existing = real_keys.get(real_key)
        if existing is not None and existing["via_symlink"] and not entry["via_symlink"]:
            # The real location outranks a symlinked discovery: swap it in.
            aliases.setdefault(real_key, []).append(existing["path"])
            for key in ("path", "kind", "location", "is_repo_checkout", "has_install_entry", "via_symlink"):
                existing[key] = entry[key]
        else:
            aliases.setdefault(real_key, []).append(entry["path"])
        return None
    seen.add(real_key)
    entry["version"] = _read_framework_version(package_dir)
    entry["build_identity"] = _read_build_declaration(package_dir, entry["version"])
    return entry


def _scan_blender(blender_installs, blender_apps):
    root = _blender_config_root()
    for version_dir in _safe_iterdir(root):
        if not version_dir.is_dir():
            continue
        parsed = _parse_version_dir(version_dir.name)
        if parsed is None:
            continue
        extensions_dir = version_dir / "extensions"
        blender_installs.append(
            {
                "version": version_dir.name,
                "version_tuple": list(parsed),
                "extensions_dir": str(extensions_dir),
                "supported": parsed >= _minimum_blender_version(),
            }
        )
    seen = {_dedupe_key(Path(install["extensions_dir"])) for install in blender_installs}
    for app in blender_apps:
        if not app["launchable"] or app["extensions_dir"] is None:
            continue
        key = _dedupe_key(Path(app["extensions_dir"]))
        if key in seen:
            continue
        seen.add(key)
        blender_installs.append(
            {field: app[field] for field in ("version", "version_tuple", "extensions_dir", "supported")}
        )


def _scan_framework_copies(blender_installs):
    copies = []
    seen = set()
    aliases = {}
    real_keys = {}
    for install in blender_installs:
        extensions_dir = Path(install["extensions_dir"])
        if not extensions_dir.is_dir():
            continue
        for repo_dir in _safe_iterdir(extensions_dir):
            if not repo_dir.is_dir():
                continue
            for ext_dir in _safe_iterdir(repo_dir):
                candidate = ext_dir / "nexus_web"
                if candidate.is_dir():
                    entry = _probe_copy(candidate, blender_installs, seen, aliases, real_keys)
                    if entry:
                        real_keys[_dedupe_key(candidate)] = entry
                        copies.append(entry)
    extra_bases = [Path.home() / "Downloads", Path.home() / "Desktop"]
    if sys.platform.startswith("win"):
        onedrive = os.environ.get("OneDrive")
        if onedrive:
            extra_bases.extend([Path(onedrive) / "Downloads", Path(onedrive) / "Desktop"])
    for base in extra_bases:
        if not base.is_dir():
            continue
        for child in _safe_iterdir(base):
            if not child.is_dir():
                continue
            candidate = child / "nexus_web"
            if candidate.is_dir():
                entry = _probe_copy(candidate, blender_installs, seen, aliases, real_keys)
                if entry:
                    real_keys[_dedupe_key(candidate)] = entry
                    copies.append(entry)
    for real_key, names in aliases.items():
        target = real_keys.get(real_key)
        if target is not None:
            target.setdefault("aliases", []).extend(names)
    return copies


def _select_recommended_framework_index(copies):
    if any(entry.get("version") is None for entry in copies):
        return None
    versions = [entry["version"] for entry in copies if entry.get("version") is not None]
    if not versions:
        return None
    best = max(versions)
    release_group = [(index, entry) for index, entry in enumerate(copies) if entry.get("version") == best]
    if any(
        entry.get("build_identity", {}).get("status") not in {"declared", "legacy_unproven"}
        or type(entry.get("build_identity", {}).get("generation")) is not int
        for _, entry in release_group
    ):
        return None
    generation = max(entry["build_identity"]["generation"] for _, entry in release_group)
    highest = [(index, entry) for index, entry in release_group if entry["build_identity"]["generation"] == generation]
    if any(entry["build_identity"]["status"] != "declared" for _, entry in highest):
        return None
    declarations = {
        (entry["build_identity"]["format"], entry["build_identity"]["content_sha256"]) for _, entry in highest
    }
    if len(declarations) != 1:
        return None
    recommended_index = None
    for index, entry in highest:
        current = copies[recommended_index] if recommended_index is not None else None
        if current is None:
            recommended_index = index
        elif entry["is_repo_checkout"] and not current["is_repo_checkout"]:
            recommended_index = index
        elif (
            entry["is_repo_checkout"] == current["is_repo_checkout"]
            and not entry["via_symlink"]
            and current["via_symlink"]
        ):
            recommended_index = index
    return recommended_index


def _find_capable_interpreters():
    found = []
    seen = set()
    if sys.version_info >= (3, 11) and sys.executable:
        seen.add(sys.executable)
        found.append({"name": f"python{sys.version_info.major}.{sys.version_info.minor}", "path": sys.executable})
    for name in ("python3.13", "python3.12", "python3.11"):
        path = _which(name)
        if path and path not in seen:
            seen.add(path)
            found.append({"name": name, "path": path})
    uv_root = Path.home() / ".local" / "share" / "uv" / "python"
    for child in _safe_iterdir(uv_root):
        parts = child.name.split("-")
        if len(parts) < 2 or parts[0] != "cpython":
            continue
        version_parts = parts[1].split(".")
        if (
            len(version_parts) < 2
            or version_parts[0] != "3"
            or not version_parts[1].isdigit()
            or int(version_parts[1]) < 11
        ):
            continue
        for exe in (child / "bin" / "python3", child / "bin" / "python"):
            if exe.is_file() and str(exe) not in seen:
                seen.add(str(exe))
                found.append({"name": child.name, "path": str(exe)})
                break
    return found


def _which(name):
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    win = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
    if win.is_dir():
        for child in _safe_iterdir(win):
            candidate = child / "python.exe"
            if name == "python3.11" and child.name.lower().endswith("311") and candidate.is_file():
                return str(candidate)
            if name == "python3.12" and child.name.lower().endswith("312") and candidate.is_file():
                return str(candidate)
            if name == "python3.13" and child.name.lower().endswith("313") and candidate.is_file():
                return str(candidate)
    return None


def _find_blender_apps(explicit_paths=()):
    apps = []
    seen = set()
    candidates = []
    if sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            for child in _safe_iterdir(base):
                if child.name.startswith("Blender") and child.suffix == ".app":
                    exe = child / "Contents" / "MacOS" / "Blender"
                    if exe.is_file():
                        candidates.append((child.name, exe))
    elif sys.platform.startswith("win"):
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        foundation = Path(program_files) / "Blender Foundation"
        for child in _safe_iterdir(foundation):
            exe = child / "blender.exe"
            if child.name.startswith("Blender") and exe.is_file():
                candidates.append((child.name, exe))
    for raw in explicit_paths:
        exe = Path(raw).expanduser().resolve()
        if not exe.is_file():
            _fail("Blender executable does not exist: {0}".format(exe))
        candidates.append((exe.parent.name, exe))
    for name, exe in candidates:
        key = _dedupe_key(exe)
        if key in seen:
            continue
        seen.add(key)
        parsed = None
        probe_error = None
        try:
            probe = subprocess.run(
                [str(exe), "--version"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            output = probe.stdout or probe.stderr
            match = re.search(r"\bBlender\s+(\d+)\.(\d+)", output)
            if probe.returncode == 0 and match:
                parsed = (int(match.group(1)), int(match.group(2)))
            else:
                probe_error = f"exit={probe.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            probe_error = f"{type(exc).__name__}: {exc}"

        if parsed is None:
            match = re.search(r"(\d+)\.(\d+)", name)
            parsed = (int(match.group(1)), int(match.group(2))) if match else None
        version = "{0}.{1}".format(*parsed) if parsed else None
        extensions_dir = _blender_config_root() / version / "extensions" if version else None
        if sys.platform.startswith("win") and (exe.parent / "portable").is_dir():
            extensions_dir = exe.parent / "portable" / "extensions"
        apps.append(
            {
                "name": name,
                "path": str(exe),
                "version": version,
                "version_tuple": list(parsed) if parsed else None,
                "extensions_dir": str(extensions_dir) if extensions_dir is not None else None,
                "launchable": probe_error is None,
                "probe_error": probe_error,
                "supported": bool(parsed and parsed >= _minimum_blender_version() and probe_error is None),
            }
        )
    return apps


def _select_recommended_blender(blender_installs, blender_apps):
    minimum = "{0}_{1}".format(*_minimum_blender_version())
    launchable = [app for app in blender_apps if app["supported"] and app["launchable"]]
    if launchable:
        selected = max(
            launchable,
            key=lambda app: (tuple(app["version_tuple"]), app["path"]),
        )
        return {
            "version": selected["version"],
            "version_tuple": selected["version_tuple"],
            "extensions_dir": selected["extensions_dir"],
            "app_path": selected["path"],
            "launchable": True,
            "selection_reason": f"highest_launchable_version_at_or_above_{minimum}",
        }

    configured = [install for install in blender_installs if install["supported"]]
    if not configured:
        return None
    selected = max(configured, key=lambda install: tuple(install["version_tuple"]))
    return {
        "version": selected["version"],
        "version_tuple": selected["version_tuple"],
        "extensions_dir": selected["extensions_dir"],
        "app_path": None,
        "launchable": False,
        "selection_reason": f"highest_configured_version_at_or_above_{minimum}",
    }


def _check_runtime():
    slug = _platform_slug()
    if slug is None:
        return {
            "status": "unsupported_platform",
            "ready": False,
            "detail": "No runtime component channel is available for this platform (macOS arm64 and Windows x64 only).",
        }
    channel = _runtime_root() / "runtime" / "packages" / slug / "v1"
    pointer = channel / "current.json"
    result = {
        "status": "missing",
        "ready": False,
        "verified": False,
        "pointer_path": str(pointer),
        "package_id": None,
        "detail": "",
    }
    try:
        (channel / "install_pending.json").lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        result["status"] = "broken"
        result["detail"] = f"Unable to check the runtime component recovery marker: {exc}"
        return result
    else:
        result["status"] = "broken"
        result["detail"] = "The runtime component installation is waiting for transaction recovery."
        return result
    try:
        if not pointer.is_file():
            pointer.lstat()
            raise ValueError("expected a regular file")
        payload = json.loads(pointer.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("expected an object")
        schema_version = payload.get("schema_version")
        if type(schema_version) is not int or schema_version != _POINTER_SCHEMA_VERSION:
            raise ValueError("unsupported pointer schema_version")
        package_id = payload.get("package_id")
        if not isinstance(package_id, str) or not _PACKAGE_ID_RE.fullmatch(package_id):
            raise ValueError("invalid package_id")
        written_at = payload.get("written_at_unix_ms")
        if written_at is not None and type(written_at) is not int:
            raise ValueError("invalid written_at_unix_ms")
    except FileNotFoundError:
        result["detail"] = "No runtime component pointer found; no runtime component is installed locally."
        return result
    except (OSError, ValueError, RecursionError) as exc:
        result["status"] = "broken"
        result["detail"] = f"Unable to read the runtime component pointer: {exc}"
        return result
    result["package_id"] = package_id
    version_dir = channel / "versions" / package_id
    executable = (
        version_dir / "NexusWebUIRuntime.app" / "Contents" / "MacOS" / "NexusWebUIRuntime"
        if slug == "macos-arm64"
        else version_dir / "nexus_web_ui_runtime" / "NexusWebUIRuntime.exe"
    )
    if not (version_dir / "ready.json").is_file() or not executable.is_file():
        result["status"] = "broken"
        result["detail"] = "The version selected by the runtime component pointer is incomplete or damaged."
        return result
    result["status"] = "ready"
    result["ready"] = True
    result["verified"] = False
    result["detail"] = (
        "The runtime component installation structure is complete (pointer, sentinel, and executable present); "
        "real runtime and compatibility validation was not performed."
    )
    return result


def main(argv):
    extra_paths = []
    blender_paths = []
    index = 1
    while index < len(argv):
        if argv[index] == "--extra-path" and index + 1 < len(argv):
            extra_paths.append(argv[index + 1])
            index += 2
        elif argv[index] == "--blender" and index + 1 < len(argv):
            blender_paths.append(argv[index + 1])
            index += 2
        else:
            _fail(
                "Unknown argument: {0} (available: --extra-path <directory>, --blender <executable>)".format(
                    argv[index]
                )
            )
    blender_apps = _find_blender_apps(blender_paths)
    blender_installs = []
    _scan_blender(blender_installs, blender_apps)
    copies = _scan_framework_copies(blender_installs)
    seen_real = {_dedupe_key(Path(c["path"])) for c in copies}
    extra_path_reports = []
    for raw in extra_paths:
        candidate = Path(raw).expanduser()
        report = {"requested": raw, "framework_path": None, "status": "invalid"}
        if not candidate.is_dir():
            report["reason"] = "Directory does not exist"
            extra_path_reports.append(report)
            continue
        package_dir = candidate if candidate.name == "nexus_web" else candidate / "nexus_web"
        entry = _probe_copy(package_dir, blender_installs, set(), {}, {})
        report["framework_path"] = str(package_dir)
        if entry:
            real_key = _dedupe_key(package_dir)
            if real_key in seen_real:
                report["status"] = "duplicate"
                extra_path_reports.append(report)
                continue
            seen_real.add(real_key)
            entry["version"] = _read_framework_version(package_dir)
            copies.append(entry)
            report["status"] = "accepted"
        else:
            report["reason"] = "Could not find valid nexus_web/__init__.py and py.typed files"
        extra_path_reports.append(report)
    recommended_index = _select_recommended_framework_index(copies)
    for index, entry in enumerate(copies):
        raw = entry["version"]
        entry["version"] = ".".join(str(part) for part in raw) if raw else None
        entry["recommended"] = index == recommended_index

    python_interpreters = _find_capable_interpreters()
    installer_index = recommended_index
    if installer_index is not None and not copies[installer_index]["has_install_entry"]:
        installer_index = None
    installer_framework = copies[installer_index]["path"] if installer_index is not None else None
    installer_python = python_interpreters[0]["path"] if python_interpreters else None
    runtime = _check_runtime()
    if runtime["status"] == "unsupported_platform":
        installer_unavailable_reason = "unsupported_platform"
    elif installer_framework is None:
        installer_unavailable_reason = "entry_missing"
    elif installer_python is None:
        installer_unavailable_reason = "python_3_11_missing"
    else:
        installer_unavailable_reason = None
    installer_available = installer_unavailable_reason is None
    installer_base_command = (
        [installer_python, "-m", "nexus_web.runtime_downloader", "install"] if installer_available else None
    )
    runtime_installer = {
        "available": installer_available,
        "requires_user_confirmation": True,
        "framework_source": installer_framework,
        "python": installer_python,
        "unavailable_reason": installer_unavailable_reason,
        "cwd": str(Path(installer_framework).parent) if installer_framework else None,
        "online_command": (
            [*installer_base_command, "--online", "--json", "--yes"] if installer_base_command else None
        ),
        "local_zip_command": (
            [*installer_base_command, "--zip", "<ABSOLUTE_RUNTIME_ZIP>", "--json", "--yes"]
            if installer_base_command
            else None
        ),
    }

    recommended_blender = _select_recommended_blender(blender_installs, blender_apps)
    recommended_app_path = recommended_blender.get("app_path") if recommended_blender else None
    recommended_extensions = _dedupe_key(Path(recommended_blender["extensions_dir"])) if recommended_blender else None
    for install in blender_installs:
        install["recommended"] = _dedupe_key(Path(install["extensions_dir"])) == recommended_extensions
    for app in blender_apps:
        app["recommended"] = app["path"] == recommended_app_path

    problems = []
    if recommended_blender is None:
        problems.append("missing_blender")
    if recommended_index is None:
        problems.append("missing_framework")
    if runtime["status"] != "ready":
        problems.append("runtime_" + runtime["status"])
    summary = "ready" if not problems else "+".join(problems)

    hints = []
    minimum = "{0}.{1}".format(*_minimum_blender_version())
    if recommended_blender is None:
        hints.append(f"No supported Blender version detected ({minimum} or later); install Blender first.")
    if not copies:
        hints.append(
            "No framework copy found (nexus_web/); provide the official repository, archive, or framework directory."
        )
    elif recommended_index is None:
        hints.append(
            "The candidate with the highest version is missing a build identity, has an unknown identity, or conflicts with "
            "another candidate, so no reliable source can be recommended; check each framework copy's build_identity, "
            "then provide a validated official framework."
        )
    if runtime["status"] == "missing":
        hints.append(
            "Runtime component is not installed: opening any Nexus add-on window will show the download card, or "
            "install a local package offline."
        )
    elif runtime["status"] == "broken":
        hints.append("Runtime component is damaged: reinstall it using the download card or a local package.")
    elif runtime["status"] == "unsupported_platform":
        hints.append(runtime["detail"])
    if len(copies) > 1:
        hints.append(
            f"Detected {len(copies)} framework copies: multiple copies are normal; do not remove them. Note: enabling "
            "or refreshing an add-on midway through a Blender session can trigger copy election and require a Blender "
            "restart; a clean restart is expected behavior, not a failure."
        )
    invalid_extra_paths = [item for item in extra_path_reports if item["status"] == "invalid"]
    if invalid_extra_paths:
        hints.append(f"{len(invalid_extra_paths)} --extra-path value(s) are invalid; check extra_paths in the report.")

    _json_out(
        {
            "schema": 1,
            "tool": "nexus-web-check-env",
            "platform": {"system": sys.platform, "machine": platform.machine()},
            "blender": {
                "supported_versions": f"{minimum}+",
                "installs": blender_installs,
                "ok": recommended_blender is not None,
                "recommended": recommended_blender,
            },
            "framework_copies": copies,
            "extra_paths": extra_path_reports,
            "recommended_framework_source": (
                copies[recommended_index]["path"] if recommended_index is not None else None
            ),
            "blender_apps": blender_apps,
            "python_interpreters": python_interpreters,
            "runtime": runtime,
            "runtime_installer": runtime_installer,
            "summary": summary,
            "hints": hints,
        }
    )


if __name__ == "__main__":
    try:
        main(sys.argv)
    except Exception as exc:  # the checker must never crash without a report
        _fail(f"Environment checker failed: {type(exc).__name__}: {exc}")
