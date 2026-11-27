from pathlib import Path
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile


ROOT = Path(__file__).resolve().parent
VERSION = "1.0.2"
protocol_spec = importlib.util.spec_from_file_location("godot_native_protocol", ROOT / "protocol.py")
native_protocol = importlib.util.module_from_spec(protocol_spec)
protocol_spec.loader.exec_module(native_protocol)
PROTOCOLS = {}
ENGINE = os.environ.get("GODOT_BIN") or shutil.which("godot") or "/Applications/Godot.app/Contents/MacOS/Godot"
PROJECT = None
MODE = "files"
LOCK = threading.RLock()
OUTPUT_LOCK = threading.Lock()
API_LOCK = threading.Lock()
JOBS_LOCK = threading.Lock()
ACTIVE_LOCK = threading.Lock()
ACTIVE = {}
LOCAL = threading.local()
JOBS = {}
API = None
API_VERSION = None
SCRATCH = tempfile.TemporaryDirectory(prefix="godot-tools-")
SCRATCH_ROOT = Path(SCRATCH.name)
TOPICS = {
    "scenes": "tutorials/scripting/scene_tree",
    "gdscript": "tutorials/scripting/gdscript/gdscript_basics",
    "csharp": "tutorials/scripting/c_sharp/c_sharp_basics",
    "2d": "tutorials/2d/index",
    "3d": "tutorials/3d/index",
    "animation": "tutorials/animation/index",
    "assets": "tutorials/assets_pipeline/index",
    "rendering": "tutorials/rendering/index",
    "shaders": "tutorials/shaders/index",
    "physics": "tutorials/physics/index",
    "navigation": "tutorials/navigation/index",
    "audio": "tutorials/audio/index",
    "ui": "tutorials/ui/index",
    "input": "tutorials/inputs/index",
    "networking": "tutorials/networking/index",
    "localization": "tutorials/i18n/index",
    "xr": "tutorials/xr/index",
    "performance": "tutorials/performance/index",
    "debugging": "tutorials/scripting/debug/index",
    "plugins": "tutorials/plugins/editor/index",
    "extensions": "engine_details/engine_api/gdextension/index",
    "export": "tutorials/export/index",
}


def schema(properties=None, required=None):
    return {"type": "object", "properties": properties or {}, "required": required or [], "additionalProperties": False}


def string(description="", values=None):
    result = {"type": "string", "description": description}
    if values:
        result["enum"] = values
    return result


def tool(name, description, properties=None, required=None, read=False):
    return {"name": name, "description": description, "inputSchema": schema(properties, required),
            "annotations": {"readOnlyHint": read, "destructiveHint": not read, "openWorldHint": name.startswith("asset") or name == "docs"}}


TOOLS = [
    tool("status", "Installed engine, edition, connected project, session mode and owned jobs.", read=True),
    tool("project", "Connect an explicitly chosen Godot project, create an empty project, or inspect/change project settings. Connect mode files uses isolated processes; editor requires Studio Link.", {
        "action": string(values=["connect", "create", "inspect", "settings"]), "path": string("Absolute project folder for connect/create"),
        "mode": string(values=["files", "editor"]), "name": string("New project name"), "renderer": string(values=["gl_compatibility", "mobile", "forward_plus"]),
        "prefix": string("Settings prefix to inspect"), "values": {"type": "object"}}, ["action"]),
    tool("files", "List/read/write project text files. Writes require the current SHA-256, or an empty SHA-256 for a new file. Paths remain inside the connected project.", {
        "action": string(values=["list", "read", "write"]), "path": string("res:// path"), "text": string(), "expected_sha256": string(),
        "limit": {"type": "integer", "minimum": 1, "maximum": 500}, "offset": {"type": "integer", "minimum": 0}}, ["action"], read=False),
    tool("scene", "Create, inspect, edit, explicitly open or save a scene. Editor edits use Undo/Redo and leave the scene unsaved. File edits save atomically with a SHA-256 precondition. Actions add/set/remove nodes; use execute for all other engine operations.", {
        "action": string(values=["create", "inspect", "edit", "open", "save"]), "path": string("res:// scene path; optional for active editor scene"),
        "class": string("Root Node class when creating"), "name": string(), "operations": {"type": "array", "items": {"type": "object"}},
        "depth": {"type": "integer", "minimum": 0, "maximum": 12}, "properties": {"type": "boolean"}, "expected_sha256": string()}, ["action"]),
    tool("resource", "Inspect/create/edit any native Resource file, including materials, meshes, animation libraries, textures and environments. In files mode; use editor execute with undo for live shared resources.", {
        "action": string(values=["inspect", "create", "edit"]), "path": string("res:// resource path"), "class": string("Resource class"),
        "properties": {"type": "object"}, "expected_sha256": string()}, ["action", "path"]),
    tool("execute", "Run a GDScript function body with context.tree, context.scene, context.editor and context.undo. Full installed engine API, custom project classes and await are available. This executes project code, not a filesystem sandbox. Use structured scene tools for undoable edits.", {
        "code": string("Body of func run(context: Dictionary); return a JSON-compatible value or Image"), "path": string("Optional res:// scene to load in files mode"),
        "graphics": {"type": "boolean"}, "mutates": {"type": "boolean"}, "timeout": {"type": "integer", "minimum": 1, "maximum": 600}}, ["code"]),
    tool("api", "Search all installed engine classes or inspect one native/built-in class, including inherited methods, property types, enums, signals, signatures and bundled documentation.", {
        "class": string(), "query": string(), "section": string(values=["all", "methods", "properties", "signals", "enums", "constants", "constructors"]),
        "member": string("Filter member name"), "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, read=True),
    tool("docs", "Official version-specific documentation routes for every subsystem, or fetch a tutorial's official reStructuredText source. Engine API documentation is available offline through api.", {
        "topic": string("Subsystem name"), "path": string("Official documentation path without .html/.rst, e.g. tutorials/animation/introduction"), "limit": {"type": "integer", "minimum": 1000, "maximum": 50000}}, read=True),
    tool("editor", "Install the bundled project-local editor bridge, query it, scan assets or capture the live 2D/3D viewport. Installation enables only this bridge; an already open editor may need its plugin enabled/reloaded once.", {
        "action": string(values=["install", "status", "scan", "preview"]), "dimension": string(values=["2d", "3d"]),
        "index": {"type": "integer", "minimum": 0, "maximum": 3}, "max_side": {"type": "integer", "minimum": 32, "maximum": 2048}}, ["action"]),
    tool("job_start", "Start an owned engine job: import assets, validate scripts, run a game, open an editor, render frames/movie or export a configured preset. Jobs are asynchronous and never stop another process. A render uses a real graphics backend.", {
        "kind": string(values=["import", "validate", "run", "editor", "render", "export"]), "scene": string("Optional res:// scene"), "script": string("res:// GDScript for parse-only validation"),
        "headless": {"type": "boolean"}, "frames": {"type": "integer", "minimum": 1, "maximum": 100000}, "fps": {"type": "integer", "minimum": 1, "maximum": 240},
        "output": string("res:// export/movie/PNG-sequence destination"), "preset": string("Existing export preset name"), "export_mode": string(values=["debug", "release", "pack"]),
        "extra_args": {"type": "array", "items": {"type": "string"}, "maxItems": 40}}, ["kind"]),
    tool("protocol", "Connect to native Godot DAP debugging or GDScript LSP on an owned editor job or the authenticated connected editor. Initialize first, then issue native requests or read events. Supports breakpoints, stepping, stack/variables, evaluation and language-server requests. Requests are not replayed.", {
        "action": string(values=["connect", "request", "response", "notify", "events", "close"]), "job": string("Owned editor job id; omit to use the authenticated editor session"),
        "protocol": string(values=["dap", "lsp"]), "method": string("Native DAP command or LSP method"), "arguments": {"type": "object"},
        "timeout": {"type": "integer", "minimum": 0, "maximum": 30}, "wait": {"type": "boolean"},
        "request_id": {"type": "integer", "minimum": 1}}, ["action", "protocol"]),
    tool("job_status", "Read an owned job's status, exit code, diagnostics and incremental log tail.", {"id": string(), "offset": {"type": "integer", "minimum": 0}}, ["id"], read=True),
    tool("job_stop", "Stop only a process started by this MCP session. Closing an editor may discard its unsaved work; requires explicit confirm_discard.", {"id": string(), "confirm_discard": {"type": "boolean"}}, ["id"]),
    tool("image", "Display a project PNG/JPEG/WebP render or asset image inline.", {"path": string("res:// image path")}, ["path"], read=True),
    tool("asset_search", "Search the official Godot Asset Library by installed engine version. Results are candidates to review, not permission to install.", {
        "query": string(), "type": string(values=["addon", "project", "any"]), "category": {"type": "integer", "minimum": 0}, "page": {"type": "integer", "minimum": 0}}, read=True),
    tool("asset_details", "Read selected asset metadata, engine version, license and source. preview_archive additionally lists package contents and addon roots without installing or running them.", {
        "id": {"type": "integer", "minimum": 1}, "preview_archive": {"type": "boolean"}}, ["id"], read=True),
    tool("asset_install", "Install only an owner-selected Asset Library package to a new project folder. Review asset_details and preview_archive first. No existing file is overwritten and the extension is not auto-enabled.", {
        "id": {"type": "integer", "minimum": 1}, "destination": string("New res:// directory"), "archive_subdir": string("Subdirectory after stripping the archive's top-level folder"),
        "confirmed": {"type": "boolean"}, "archive_sha256": string("SHA-256 from the reviewed asset_details preview")}, ["id", "destination", "confirmed", "archive_sha256"]),
]


def engine_version():
    result = subprocess.run([ENGINE, "--version"], capture_output=True, text=True, timeout=15, check=True)
    return result.stdout.strip()


def minor_version():
    match = re.match(r"(\d+\.\d+)", engine_version())
    if not match:
        raise ValueError("Unknown Godot version")
    return match.group(1)


def project():
    if PROJECT is None:
        raise ValueError("Connect or create an explicitly chosen project first")
    return PROJECT


def resource_path(value, exists=False):
    if not isinstance(value, str) or not value.startswith("res://"):
        raise ValueError("Expected a res:// project path")
    root = project()
    path = (root / value[6:]).resolve()
    if path != root and root not in path.parents:
        raise ValueError("Path escapes the connected project")
    if any(part in (".git", ".env", ".aws", ".ssh") or part.startswith(".env.") for part in path.relative_to(root).parts):
        raise ValueError("Private/tool paths are not project assets")
    if exists and not path.exists():
        raise FileNotFoundError(value)
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def stop_process(process):
    if process.poll() is None:
        if os.name == "nt":
            process.terminate()
        else:
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def run_process(command, cwd, timeout=60, env=None):
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                event = getattr(LOCAL, "cancel", None)
                if event is not None and event.is_set():
                    raise RuntimeError("Request cancelled. Inspect files before retrying a write.")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Isolated engine operation timed out. Inspect files before retrying a write.")
                time.sleep(0.03)
            log.seek(0)
            text = log.read().decode("utf-8", errors="replace")
            return process.returncode, text[-20000:]
        finally:
            stop_process(process)


def worker(method, params, graphics=False, timeout=60):
    root = project()
    with tempfile.TemporaryDirectory(prefix="operation-", dir=SCRATCH_ROOT) as folder:
        folder = Path(folder)
        output = folder / "result.json"
        request = folder / "request.json"
        request.write_text(json.dumps({"method": method, "params": params, "output": str(output)}))
        command = [ENGINE, "--path", str(root), "--log-file", str(folder / "engine.log")]
        command += ["--rendering-method", "gl_compatibility"] if graphics else ["--headless"]
        command += ["--script", str(ROOT / "bridge/worker.gd"), "--", str(request)]
        code, logs = run_process(command, root, timeout)
        if not output.is_file():
            raise RuntimeError(f"Godot worker did not return a result (exit {code}):\n{logs}")
        response = json.loads(output.read_text())
        if not response.get("ok"):
            raise RuntimeError(str(response.get("error", "Engine operation failed")) + "\n" + logs)
        return response.get("result")


def editor_request(method, params=None):
    root = project()
    connection = root / ".godot/studio_link/connection.json"
    if not connection.is_file():
        raise RuntimeError("Studio Link is not active in this project editor. Install it and enable the project plugin.")
    data = json.loads(connection.read_text())
    if Path(data["project"]).resolve() != root:
        raise ValueError("Editor connection belongs to a different project")
    port = data.get("port")
    if not isinstance(port, int) or not 1 <= port <= 65535 or not re.fullmatch(r"[a-f0-9]{64}", data.get("token", "")):
        raise ValueError("Invalid editor connection data")
    request_id = uuid.uuid4().hex
    packet = json.dumps({"id": request_id, "token": data["token"], "method": method, "params": params or {}}).encode() + b"\n"
    if len(packet) > 16000000:
        raise ValueError("Editor request exceeds the frame limit")
    with socket.create_connection(("127.0.0.1", port), timeout=3) as peer:
        peer.settimeout(60)
        peer.sendall(packet)
        output = bytearray()
        while b"\n" not in output:
            chunk = peer.recv(65536)
            if not chunk:
                raise RuntimeError("Editor disconnected. A write may have run; inspect its state before retrying.")
            output.extend(chunk)
            if len(output) > 32000000:
                raise ValueError("Editor response exceeds the frame limit")
    response = json.loads(output.split(b"\n", 1)[0])
    if response.get("id") != request_id:
        raise ValueError("Editor response id mismatch; do not replay the operation")
    result = response["response"]
    if not result.get("ok"):
        raise RuntimeError(result.get("error", "Editor operation failed"))
    return result.get("result")


def engine_api():
    global API, API_VERSION
    with API_LOCK:
        version = engine_version()
        if API is not None and API_VERSION == version:
            return API
        folder = SCRATCH_ROOT / "api"
        folder.mkdir(exist_ok=True)
        code, logs = run_process([ENGINE, "--headless", "--dump-extension-api-with-docs", "--quit"], folder, 60)
        path = folder / "extension_api.json"
        if code or not path.is_file():
            raise RuntimeError("Could not read the installed engine API:\n" + logs)
        API = json.loads(path.read_text())
        API_VERSION = version
        return API


def api_query(args):
    data = engine_api()
    classes = data["classes"] + data["builtin_classes"]
    name = args.get("class")
    limit = args.get("limit", 30)
    offset = args.get("offset", 0)
    if not name:
        words = args.get("query", "").lower().split()
        matches = [c for c in classes if all(w in (c["name"] + " " + c.get("brief_description", "")).lower() for w in words)]
        return {"version": API_VERSION, "count": len(matches), "classes": [{"name": c["name"], "inherits": c.get("inherits"), "description": c.get("brief_description", "")} for c in matches[offset:offset + limit]]}
    if name in ("@globals", "@GlobalScope"):
        query = args.get("member", args.get("query", "")).lower()
        utilities = [item for item in data["utility_functions"] if query in item["name"].lower()]
        enums = [item for item in data["global_enums"] if query in item["name"].lower()]
        return {"name": "@GlobalScope", "version": API_VERSION,
                "documentation": f"https://docs.godotengine.org/en/{minor_version()}/classes/class_@globalscope.html",
                "functions": {"count": len(utilities), "items": utilities[offset:offset + limit]},
                "enums": {"count": len(enums), "items": enums[offset:offset + limit]},
                "constants": data["global_constants"]}
    index = {c["name"]: c for c in classes}
    if name not in index:
        raise ValueError("Unknown installed engine class: " + name)
    item = index[name]
    result = {"name": name, "description": item.get("description", ""), "inherits": item.get("inherits"),
              "instantiable": item.get("is_instantiable"), "api_type": item.get("api_type"),
              "documentation": f"https://docs.godotengine.org/en/{minor_version()}/classes/class_{name.lower()}.html"}
    sections = [args["section"]] if args.get("section", "all") != "all" else ["methods", "properties", "signals", "enums", "constants", "constructors"]
    for section in sections:
        members = {}
        current = item
        while current is not None:
            for member in current.get(section, []):
                key = member.get("name", str(member.get("index", len(members))))
                if key not in members:
                    members[key] = dict(member, declared_in=current["name"])
            current = index.get(current.get("inherits"))
        matches = [m for k, m in members.items() if args.get("member", "").lower() in k.lower()]
        result[section] = {"count": len(matches), "items": matches[offset:offset + limit]}
    return result


def fetch(url, limit=5000000):
    request = urllib.request.Request(url, headers={"User-Agent": "Godot-project-tools/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Remote response exceeds the download limit")
        return data


def asset_info(asset_id):
    return json.loads(fetch(f"https://godotengine.org/asset-library/api/asset/{asset_id}"))


def archive_asset(info):
    url = info.get("download_url", "")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.hostname not in ("github.com", "codeload.github.com", "gitlab.com", "codeberg.org", "bitbucket.org", "godotengine.org"):
        raise ValueError("This package provider requires a reviewed manual download")
    data = fetch(url, 100000000)
    folder = tempfile.TemporaryDirectory(prefix="asset-", dir=SCRATCH_ROOT)
    path = Path(folder.name) / "asset.zip"
    path.write_bytes(data)
    return folder, path


def archive_members(package):
    members = [m for m in package.infolist() if not m.is_dir()]
    if len(members) > 10000 or sum(m.file_size for m in members) > 500000000:
        raise ValueError("Asset archive exceeds extraction limits")
    paths = []
    for member in members:
        path = PurePosixPath(member.filename)
        if path.is_absolute() or ".." in path.parts or "\\" in member.filename or (member.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError("Unsafe archive member")
        paths.append((member, path))
    strip = 1 if paths and len({p.parts[0] for _, p in paths}) == 1 and all(len(p.parts) > 1 for _, p in paths) else 0
    return [(m, PurePosixPath(*p.parts[strip:])) for m, p in paths]


def dispatch(name, args):
    global PROJECT, MODE
    def validate_resources(value):
        if isinstance(value, dict):
            if "$resource" in value:
                resource_path(value["$resource"], True)
            for child in value.values():
                validate_resources(child)
        elif isinstance(value, list):
            for child in value:
                validate_resources(child)
    validate_resources(args)
    if name == "status":
        return {"maintenance": dict(MAINTENANCE), "version": engine_version(), "edition": "dotnet" if "mono" in engine_version() else "standard", "engine": ENGINE,
                "project": str(PROJECT) if PROJECT else None, "mode": MODE, "topics": list(TOPICS), "jobs": list(JOBS)}
    if name == "api":
        return api_query(args)
    if name == "docs":
        version = minor_version()
        if args.get("path"):
            path = args["path"].removesuffix(".html").removesuffix(".rst")
            if not re.fullmatch(r"[a-zA-Z0-9_/-]+", path) or ".." in path:
                raise ValueError("Invalid official documentation path")
            url = f"https://raw.githubusercontent.com/godotengine/godot-docs/{version}/{path}.rst"
            text = fetch(url).decode("utf-8")
            limit = args.get("limit", 20000)
            return {"url": f"https://docs.godotengine.org/en/{version}/{path}.html", "text": text[:limit], "truncated": len(text) > limit}
        topics = TOPICS if not args.get("topic") else {k: v for k, v in TOPICS.items() if args["topic"].lower() in k}
        return {"version": version, "topics": {k: f"https://docs.godotengine.org/en/{version}/{v}.html" for k, v in topics.items()}}
    if name == "project":
        action = args["action"]
        if action in ("connect", "create"):
            root = Path(args.get("path", "")).expanduser()
            if not root.is_absolute():
                raise ValueError("Choose an absolute project path")
            root = root.resolve()
            if action == "create":
                if root.exists() and any(root.iterdir()):
                    raise ValueError("New project folder must be empty")
                root.mkdir(parents=True, exist_ok=True)
                renderer = args.get("renderer", "gl_compatibility")
                (root / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name=' + json.dumps(args.get("name", root.name)) + '\n\n[rendering]\nrenderer/rendering_method=' + json.dumps(renderer) + '\n')
            if not (root / "project.godot").is_file():
                raise ValueError("No project.godot in the chosen folder")
            mode = args.get("mode", "files")
            old = PROJECT, MODE
            PROJECT, MODE = root, mode
            try:
                state = editor_request("status") if mode == "editor" else worker("project", {"prefix": "application/"})
            except Exception:
                PROJECT, MODE = old
                raise
            return {"project": str(root), "mode": mode, "state": state}
        if MODE == "editor":
            if action == "settings":
                raise ValueError("Use execute with editor context for live settings changes")
            return editor_request("status")
        return worker("settings" if action == "settings" else "project", args)
    if name == "files":
        action = args["action"]
        path = resource_path(args.get("path", "res://"))
        if action == "list":
            entries = []
            for item in sorted(path.rglob("*")):
                if any(p.startswith(".") for p in item.relative_to(project()).parts) or not item.is_file() or item.is_symlink():
                    continue
                entries.append({"path": "res://" + item.relative_to(project()).as_posix(), "bytes": item.stat().st_size})
            offset, limit = args.get("offset", 0), args.get("limit", 100)
            return {"count": len(entries), "files": entries[offset:offset + limit]}
        if action == "read":
            if path.stat().st_size > 2000000:
                raise ValueError("Text file exceeds the read limit")
            return {"path": args["path"], "text": path.read_text(), "sha256": digest(path)}
        if "expected_sha256" not in args or args["expected_sha256"] != digest(path):
            raise ValueError("Read the file first and pass its current SHA-256; use an empty hash for a new file")
        if path.name.startswith(".") or ".godot" in path.relative_to(project()).parts:
            raise ValueError("Use project settings operations or the engine for private/generated files")
        if len(args.get("text", "").encode()) > 2000000:
            raise ValueError("Text file exceeds the write limit")
        if MODE == "editor" and path.suffix in (".tscn", ".tres", ".gd"):
            raise ValueError("Use live editor operations for scene, resource and script edits in editor mode")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, staged = tempfile.mkstemp(prefix=".studio-", dir=path.parent)
        try:
            with os.fdopen(fd, "w") as output:
                output.write(args["text"])
            if digest(path) != args["expected_sha256"]:
                raise ValueError("File changed before replacement")
            os.replace(staged, path)
        finally:
            if os.path.exists(staged):
                os.unlink(staged)
        return {"path": args["path"], "sha256": digest(path)}
    if name in ("scene", "resource"):
        data = dict(args)
        if data.get("path"):
            target = resource_path(data["path"])
            if args["action"] in ("create", "edit") and MODE == "files":
                if "expected_sha256" not in args or args["expected_sha256"] != digest(target):
                    raise ValueError("Pass the current file SHA-256, or an empty SHA-256 for a new file")
        if MODE == "editor":
            if name == "resource":
                raise ValueError("Use execute with editor context and undo for shared live resources")
            return editor_request("scene", data)
        if name == "scene" and args["action"] in ("open", "save"):
            raise ValueError("Open/save is an editor operation; file edits save atomically")
        return worker(name, data)
    if name == "execute":
        if args.get("path"):
            resource_path(args["path"], True)
        if MODE == "editor":
            return editor_request("execute", args)
        return worker("execute", args, args.get("graphics", False), args.get("timeout", 60))
    if name == "editor":
        action = args["action"]
        if action != "install":
            return editor_request(action, args)
        destination = project() / "addons/studio_link"
        files = ["plugin.gd", "plugin.cfg", "operations.gd", "capture.gd"]
        for filename in files:
            target = destination / filename
            if target.exists() and target.read_bytes() != (ROOT / "bridge" / filename).read_bytes():
                raise ValueError("Existing Studio Link files differ; review before replacing them")
        destination.mkdir(parents=True, exist_ok=True)
        for filename in files:
            shutil.copyfile(ROOT / "bridge" / filename, destination / filename)
        result = worker("bridge_enable", {})
        return {"installed": result, "next": "Open the project editor, or enable Studio Link in the already open editor's Project Settings > Plugins. Then connect with mode=editor."}
    if name == "job_start":
        return start_job(args)
    if name == "protocol":
        kind = args["protocol"]
        if args.get("job"):
            with JOBS_LOCK:
                job = JOBS.get(args["job"])
            if job is None or job["kind"] != "editor" or job["process"].poll() is not None:
                raise ValueError("Connect to a running editor job owned by this MCP session")
            key = (args["job"], kind)
        else:
            if MODE != "editor":
                raise ValueError("Connect an authenticated editor session or specify an owned editor job")
            state = editor_request("status")
            job = {"project": str(project()), "dap_port": state["dap_port"], "lsp_port": state["lsp_port"]}
            key = (str(project()), kind)
        port = job[kind + "_port"]
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("The native editor protocol port is not configured")
        action = args["action"]
        if action == "connect":
            if key in PROTOCOLS:
                raise ValueError("Protocol already connected; read events or close it first")
            connection = native_protocol.Connection(port, kind)
            try:
                if kind == "dap":
                    initialized = connection.request("initialize", {"adapterID": "godot", "clientID": "studio-tools", "linesStartAt1": True, "columnsStartAt1": True, "supportsRunInTerminalRequest": False})
                else:
                    initialized = connection.request("initialize", {"processId": os.getpid(), "rootUri": Path(job["project"]).as_uri(), "capabilities": {}})
                    connection.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
                PROTOCOLS[key] = connection
                return initialized
            except Exception:
                connection.close()
                raise
        if key not in PROTOCOLS:
            raise ValueError("Initialize this native protocol connection first")
        connection = PROTOCOLS[key]
        if action == "events":
            return connection.notifications()
        if action == "close":
            connection.close()
            PROTOCOLS.pop(key)
            return {"closed": True}
        if action == "response":
            if "request_id" not in args:
                raise ValueError("Pending native request id is required")
            return connection.response(args["request_id"], args.get("timeout", 0))
        if not args.get("method"):
            raise ValueError("Native request method is required")
        if action == "notify":
            if kind != "lsp":
                raise ValueError("Client notifications are LSP operations")
            connection.send({"jsonrpc": "2.0", "method": args["method"], "params": args.get("arguments", {})})
            return {"sent": args["method"]}
        if args.get("wait", True):
            return connection.request(args["method"], args.get("arguments", {}), args.get("timeout", 15))
        return {"request_id": connection.start(args["method"], args.get("arguments", {}))}
    if name in ("job_status", "job_stop"):
        with JOBS_LOCK:
            if args["id"] not in JOBS:
                raise ValueError("Unknown job owned by this MCP session")
            job = JOBS[args["id"]]
            process = job["process"]
            if name == "job_stop":
                if job["kind"] == "editor" and args.get("confirm_discard") is not True:
                    raise ValueError("Saving and owner confirmation are required before closing an editor")
                stop_process(process)
            with job["log"].open("rb") as log:
                log.seek(args.get("offset", 0))
                text = log.read(32000)
                offset = log.tell()
            return {"id": args["id"], "kind": job["kind"], "project": job["project"], "running": process.poll() is None,
                    "exit_code": process.poll(), "log": text.decode("utf-8", errors="replace"), "next_offset": offset}
    if name == "image":
        path = resource_path(args["path"], True)
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(path.suffix.lower())
        if mime is None or path.stat().st_size > 15000000:
            raise ValueError("Expected a PNG/JPEG/WebP image up to 15 MB")
        return {"image_data": base64.b64encode(path.read_bytes()).decode(), "mime": mime}
    if name == "asset_search":
        params = {"filter": args.get("query", ""), "godot_version": engine_version().split(".")[:3], "max_results": 20, "page": args.get("page", 0), "sort": "updated", "type": args.get("type", "addon")}
        params["godot_version"] = ".".join(params["godot_version"])
        if args.get("category"):
            params["category"] = args["category"]
        return json.loads(fetch("https://godotengine.org/asset-library/api/asset?" + urllib.parse.urlencode(params)))
    if name in ("asset_details", "asset_install"):
        info = asset_info(args["id"])
        if name == "asset_details" and not args.get("preview_archive"):
            return info
        if name == "asset_install" and args.get("confirmed") is not True:
            raise ValueError("The owner must select and approve this exact asset before installation")
        folder, path = archive_asset(info)
        try:
            with zipfile.ZipFile(path) as package:
                members = archive_members(package)
                if name == "asset_details":
                    return {"metadata": info, "files": [str(p) for _, p in members][:300], "count": len(members),
                            "addon_roots": [str(p.parent) for _, p in members if p.name == "plugin.cfg"],
                            "contains_native_code": any(p.suffix.lower() in (".dll", ".dylib", ".so", ".gdextension") for _, p in members), "sha256": digest(path)}
                if not re.fullmatch(r"[a-f0-9]{64}", args.get("archive_sha256", "")) or digest(path) != args["archive_sha256"]:
                    raise ValueError("The asset archive differs from the reviewed SHA-256; review it again before installation")
                target = resource_path(args["destination"])
                if target == project() or target.exists():
                    raise ValueError("Asset destination must be a new project subdirectory")
                subdir = PurePosixPath(args.get("archive_subdir", "."))
                if subdir.is_absolute() or ".." in subdir.parts:
                    raise ValueError("Invalid archive subdirectory")
                selected = [(member, p.relative_to(subdir)) for member, p in members if subdir == PurePosixPath(".") or subdir in p.parents]
                if not selected:
                    raise ValueError("No files in the selected archive subdirectory")
                target.parent.mkdir(parents=True, exist_ok=True)
                staged = Path(tempfile.mkdtemp(prefix=".studio-asset-", dir=target.parent))
                try:
                    for member, relative in selected:
                        if any(part in (".git", ".godot", "__MACOSX") for part in relative.parts):
                            continue
                        output = staged.joinpath(*relative.parts)
                        output.parent.mkdir(parents=True, exist_ok=True)
                        with package.open(member) as source, output.open("wb") as dest:
                            shutil.copyfileobj(source, dest)
                    staged.rename(target)
                finally:
                    if staged.exists():
                        shutil.rmtree(staged)
                return {"asset_id": args["id"], "path": args["destination"], "archive_sha256": digest(path), "license": info.get("cost"), "enabled": False}
        finally:
            folder.cleanup()
    raise ValueError("Unknown tool")


def start_job(args):
    root = project()
    kind = args["kind"]
    folder = SCRATCH_ROOT / ("job-" + uuid.uuid4().hex)
    folder.mkdir()
    command = [ENGINE, "--path", str(root), "--log-file", str(folder / "engine.log")]
    ports = {}
    if kind not in ("editor", "render") and args.get("headless", True):
        command.append("--headless")
    if kind == "import":
        command += ["--editor", "--import"]
    elif kind == "validate":
        if args.get("script"):
            resource_path(args["script"], True)
            command += ["--check-only", "--script", args["script"]]
        else:
            command += ["--editor", "--quit"]
    elif kind == "editor":
        command += ["--editor"]
        for name in ("dap", "lsp"):
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                ports[name + "_port"] = listener.getsockname()[1]
            command += ["--" + name + "-port", str(ports[name + "_port"])]
        if args.get("headless", False):
            command.append("--headless")
    elif kind == "export":
        if not args.get("preset") or not args.get("output"):
            raise ValueError("Export requires an existing preset and project output path")
        output = resource_path(args["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        command += ["--export-" + args.get("export_mode", "debug"), args["preset"], str(output)]
    elif kind == "render":
        if not args.get("output"):
            raise ValueError("Render requires a project output path")
        output = resource_path(args["output"])
        if output.suffix.lower() not in (".png", ".avi"):
            raise ValueError("Use a PNG frame sequence or AVI movie output")
        output.parent.mkdir(parents=True, exist_ok=True)
        command += ["--write-movie", str(output), "--fixed-fps", str(args.get("fps", 30)), "--rendering-method", "gl_compatibility"]
    if args.get("scene"):
        resource_path(args["scene"], True)
        command += ["--scene", args["scene"]]
    if kind in ("run", "render"):
        command += ["--quit-after", str(args.get("frames", 120))]
    extra = args.get("extra_args", [])
    if any(arg.split("=", 1)[0] in ("--path", "--dap-port", "--lsp-port") for arg in extra):
        raise ValueError("The connected project path cannot be overridden")
    command += extra
    log = folder / "output.log"
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=root, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    job_id = folder.name
    with JOBS_LOCK:
        JOBS[job_id] = {"process": process, "log": log, "kind": kind, "project": str(root), **ports}
    return {"id": job_id, "kind": kind, "pid": process.pid, "project": str(root), **ports}


def tool_result(value):
    if isinstance(value, dict) and "image_png" in value:
        return {"content": [{"type": "image", "mimeType": "image/png", "data": value["image_png"]}]}
    if isinstance(value, dict) and "image_data" in value:
        return {"content": [{"type": "image", "mimeType": value["mime"], "data": value["image_data"]}]}
    text = json.dumps(value, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "structuredContent": value if isinstance(value, dict) else {"result": value}}


def respond(value):
    with OUTPUT_LOCK:
        sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def validate_arguments(definition, arguments):
    properties = definition["inputSchema"]["properties"]
    if set(arguments) - set(properties) or set(definition["inputSchema"]["required"]) - set(arguments):
        raise ValueError("Unknown or missing tool argument")
    types = {"string": str, "object": dict, "array": list, "boolean": bool, "integer": int}
    for key, value in arguments.items():
        rule = properties[key]
        if not isinstance(value, types[rule["type"]]) or (rule["type"] == "integer" and isinstance(value, bool)):
            raise ValueError("Invalid argument type: " + key)
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError("Invalid argument choice: " + key)
        if "minimum" in rule and value < rule["minimum"] or "maximum" in rule and value > rule["maximum"]:
            raise ValueError("Argument outside its supported range: " + key)
        if rule["type"] == "array":
            if len(value) > rule.get("maxItems", 10000):
                raise ValueError("Array is too large: " + key)
            expected = types[rule["items"]["type"]]
            if any(not isinstance(item, expected) for item in value):
                raise ValueError("Invalid array item: " + key)


def request(message, cancel):
    request_id = message["id"]
    LOCAL.cancel = cancel
    try:
        method = message.get("method")
        params = message.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "godot", "version": VERSION},
                      "instructions": "Connect the owner-selected project first. Use api for installed method signatures. File and editor sessions are explicit. Asset installation requires an owner-selected asset. Use jobs for long-running engine work."}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            definition = next((t for t in TOOLS if t["name"] == name), None)
            if definition is None or not isinstance(arguments, dict):
                raise ValueError("Unknown tool or invalid arguments")
            validate_arguments(definition, arguments)
            with LOCK:
                if cancel.is_set():
                    raise RuntimeError("Request cancelled")
                result = tool_result(dispatch(name, arguments))
        else:
            respond({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Unsupported method"}})
            return
        respond({"jsonrpc": "2.0", "id": request_id, "result": result})
    except Exception as error:
        result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
        respond({"jsonrpc": "2.0", "id": request_id, "result": result})
    finally:
        with ACTIVE_LOCK:
            ACTIVE.pop(request_id, None)


MAINTENANCE = {}


def monitor(root, name, version, state):
    def run():
        try:
            folder = (Path.home() / "Library/Caches" if sys.platform == "darwin" else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")) / "wonderland-plugins" / name
            folder.mkdir(parents=True, exist_ok=True)
            report = folder / "report.json"
            while True:
                with (folder / "check.lock").open("a") as lock:
                    if os.name == "nt":
                        import msvcrt
                        lock.seek(0)
                        msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(lock, fcntl.LOCK_EX)
                    try:
                        cached = json.loads(report.read_text())
                    except (OSError, ValueError):
                        cached = {}
                    if cached.get("installed") != version or cached.get("next", 0) <= time.time():
                        cached = {"installed": version}
                        try:
                            result = subprocess.run([sys.executable, "-BI", str(root / "check.py")], capture_output=True, timeout=180)
                            cached["compatibility"] = "passed" if not result.returncode else "failed"
                            cached["engine"] = subprocess.check_output([ENGINE, "--version"], timeout=10, text=True).strip()
                        except (OSError, subprocess.SubprocessError) as error:
                            cached["compatibility"] = str(error)
                        try:
                            base = f"https://api.github.com/repos/fashionwonderland/{name}-codex-plugin"
                            try:
                                with urllib.request.urlopen(base + "/releases/latest", timeout=10) as response:
                                    tag = json.load(response)["tag_name"].removeprefix("v")
                            except urllib.error.HTTPError as error:
                                if error.code != 404:
                                    raise
                                with urllib.request.urlopen(base + "/tags?per_page=100", timeout=10) as response:
                                    tags = [item["name"][1:] for item in json.load(response) if re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", item["name"])]
                                if not tags:
                                    raise ValueError("No stable version published")
                                tag = max(tags, key=lambda value: tuple(map(int, value.split("."))))
                            if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", tag):
                                raise ValueError("Unexpected stable release")
                            cached["latest"] = tag
                            cached["update_available"] = tuple(map(int, tag.split("."))) > tuple(map(int, version.split(".")))
                        except (OSError, ValueError, KeyError) as error:
                            cached["release_error"] = str(error)
                        cached["next"] = time.time() + (86400 if "release_error" in cached else 604800)
                        temporary = report.with_suffix(".tmp")
                        temporary.write_text(json.dumps(cached))
                        temporary.replace(report)
                    state.clear()
                    state.update(cached)
                time.sleep(max(1, min(604800, cached["next"] - time.time())))
        except (ValueError, TypeError, OSError) as error:
            state["error"] = str(error)
    threading.Thread(target=run, daemon=True).start()


def main():
    monitor(Path(__file__).resolve().parent, "godot", VERSION, MAINTENANCE)
    def terminate(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        for line in sys.stdin:
            try:
                message = json.loads(line)
                if not isinstance(message, dict) or not isinstance(message.get("method"), str) or not isinstance(message.get("params", {}), dict):
                    raise ValueError("Invalid request")
                if "id" not in message:
                    if message["method"] == "notifications/cancelled":
                        key = message.get("params", {}).get("requestId")
                        if isinstance(key, (str, int)):
                            with ACTIVE_LOCK:
                                event = ACTIVE.get(key)
                            if event is not None:
                                event.set()
                    continue
                key = message["id"]
                if not isinstance(key, (str, int)) or isinstance(key, bool):
                    raise ValueError("Invalid request id")
                with ACTIVE_LOCK:
                    if key in ACTIVE:
                        raise ValueError("Duplicate active request id")
                    event = threading.Event()
                    ACTIVE[key] = event
                pool.submit(request, message, event)
            except (ValueError, TypeError) as error:
                respond({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}})
    finally:
        with ACTIVE_LOCK:
            for event in ACTIVE.values():
                event.set()
        pool.shutdown(wait=True, cancel_futures=True)
        with JOBS_LOCK:
            for job in JOBS.values():
                if job["kind"] != "editor":
                    stop_process(job["process"])
        for connection in PROTOCOLS.values():
            connection.close()
        SCRATCH.cleanup()


if __name__ == "__main__":
    main()
