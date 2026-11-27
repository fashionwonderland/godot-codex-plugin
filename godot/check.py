import argparse
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile


ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("godot_tools", ROOT / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def expect_error(call):
    try:
        call()
    except (ValueError, FileNotFoundError, RuntimeError):
        return
    raise AssertionError("Expected the operation to be refused")


def regressions():
    with tempfile.TemporaryDirectory(prefix="godot-regression-") as folder:
        project = Path(folder).resolve() / "project"
        project.mkdir()
        server.PROJECT = project
        outside = Path(folder) / "outside"
        outside.mkdir()
        (project / "link").symlink_to(outside)
        expect_error(lambda: server.resource_path("res://../outside/file"))
        expect_error(lambda: server.resource_path("res://link/file"))
        expect_error(lambda: server.resource_path("res://.git/config"))
        expect_error(lambda: server.resource_path("res://.env.production"))
        expect_error(lambda: server.dispatch("resource", {"action": "create", "properties": {"nested": {"$resource": "res://link/file"}}}))
        result = server.dispatch("files", {"action": "write", "path": "res://code.gd", "text": "extends Node\n", "expected_sha256": ""})
        expect_error(lambda: server.dispatch("files", {"action": "write", "path": "res://code.gd", "text": "wrong", "expected_sha256": ""}))
        assert server.dispatch("files", {"action": "read", "path": "res://code.gd"})["sha256"] == result["sha256"]
        definition = next(t for t in server.TOOLS if t["name"] == "scene")
        expect_error(lambda: server.validate_arguments(definition, {"action": "erase-everything"}))
        expect_error(lambda: server.validate_arguments(definition, {"action": "inspect", "depth": -1}))
        for name in ("../escape", "/absolute", "root/../../escape"):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr(name, "unsafe")
            with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
                expect_error(lambda: server.archive_members(archive))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("source/addons/example/plugin.cfg", "[plugin]\nname=\"Fixture\"\n")
            archive.writestr("source/addons/example/file.txt", "reviewed package")
        package_bytes = buffer.getvalue()
        original_info, original_archive = server.asset_info, server.archive_asset

        def fixture_archive(info):
            temporary = tempfile.TemporaryDirectory(dir=server.SCRATCH_ROOT)
            path = Path(temporary.name) / "fixture.zip"
            path.write_bytes(package_bytes)
            return temporary, path

        try:
            server.asset_info = lambda asset_id: {"asset_id": asset_id, "cost": "MIT"}
            server.archive_asset = fixture_archive
            args = {"id": 1, "destination": "res://addons/example", "archive_subdir": "addons/example", "confirmed": True, "archive_sha256": hashlib.sha256(package_bytes).hexdigest()}
            expect_error(lambda: server.dispatch("asset_install", dict(args, confirmed=False)))
            expect_error(lambda: server.dispatch("asset_install", dict(args, archive_sha256="0" * 64)))
            server.dispatch("asset_install", args)
            expect_error(lambda: server.dispatch("asset_install", args))
            assert (project / "addons/example/file.txt").read_text() == "reviewed package"
        finally:
            server.asset_info, server.archive_asset = original_info, original_archive
    client, peer = socket.socketpair()
    original_connect = server.native_protocol.socket.create_connection
    received = []

    def remote():
        buffer = bytearray()
        for _ in range(2):
            while b"\r\n\r\n" not in buffer:
                buffer.extend(peer.recv(65536))
            boundary = buffer.find(b"\r\n\r\n")
            size = int(buffer[:boundary].decode().split(":", 1)[1])
            while len(buffer) < boundary + 4 + size:
                buffer.extend(peer.recv(65536))
            request = json.loads(buffer[boundary + 4:boundary + 4 + size])
            del buffer[:boundary + 4 + size]
            received.append(request)
            time.sleep(0.05)
            response = {"jsonrpc": "2.0", "id": request["id"], "result": {"ok": True}}
            event = {"jsonrpc": "2.0", "method": "window/logMessage", "params": {"message": "framed"}}
            frames = b""
            for message in (event, response):
                data = json.dumps(message).encode()
                frames += f"Content-Length: {len(data)}\r\n\r\n".encode() + data
            peer.sendall(frames)

    connection = None
    thread = threading.Thread(target=remote)
    try:
        server.native_protocol.socket.create_connection = lambda address, timeout: client
        connection = server.native_protocol.Connection(1, "lsp")
        thread.start()
        assert connection.request("first", {"text": "Unicode \u03bb"})["result"]["ok"]
        request_id = connection.start("second", {})
        assert connection.response(request_id)["pending"]
        assert connection.response(request_id, 2)["result"]["ok"]
        assert len(received) == 2
        assert connection.notifications()["events"]
    finally:
        server.native_protocol.socket.create_connection = original_connect
        if connection is not None:
            connection.close()
        thread.join(timeout=3)
        peer.close()
    print("Path confinement, hash conflicts, reviewed asset install and native framing: OK", flush=True)


def poll(job_id, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = server.dispatch("job_status", {"id": job_id})
        if not state["running"]:
            assert state["exit_code"] == 0, state
            assert "SCRIPT ERROR:" not in state["log"], state
            return state
        time.sleep(0.1)
    raise TimeoutError("Engine job did not finish")


def stdio_check(project):
    process = subprocess.Popen([sys.executable, "-I", str(ROOT / "server.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, GODOT_BIN=server.ENGINE))
    messages = queue.Queue()
    reader = threading.Thread(target=lambda: [messages.put(json.loads(line)) for line in process.stdout], daemon=True)
    reader.start()

    def send(message):
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()

    def call(number, method, params=None):
        send({"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}})
        response = messages.get(timeout=30)
        assert response["id"] == number, response
        return response["result"]

    try:
        assert call(1, "initialize")["capabilities"]["tools"]
        tools = call(2, "tools/list")["tools"]
        assert len(tools) == len({tool["name"] for tool in tools}) == len(server.TOOLS)
        assert call(3, "ping") == {}
        assert not call(4, "tools/call", {"name": "project", "arguments": {"action": "connect", "path": str(project)}}).get("isError")
        send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "execute", "arguments": {"code": "await context.tree.create_timer(60).timeout\nreturn true"}}})
        time.sleep(0.3)
        send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 5}})
        assert messages.get(timeout=10)["result"]["isError"]
        assert call(6, "ping") == {}
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        assert not process.stderr.read(), "MCP wrote unexpected diagnostics"
        print("MCP stdio discovery, calls, cancellation and clean shutdown: OK", flush=True)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        reader.join(timeout=3)


def live(graphics):
    with tempfile.TemporaryDirectory(prefix="godot-live-") as folder:
        root = Path(folder).resolve()
        original_engine = Path(server.ENGINE)
        if original_engine.parent.name == "MacOS":
            original_app = original_engine.parents[2]
            isolated = root / original_app.name
            shutil.copytree(original_app, isolated)
            for marker in (isolated / "Contents/_sc_", isolated / "Contents/MacOS/_sc_"):
                marker.touch()
            server.ENGINE = str(isolated / "Contents/MacOS" / original_engine.name)
        project = root / "project"
        server.dispatch("project", {"action": "create", "path": str(project), "name": "Engine checks"})
        stdio_check(project)
        server.dispatch("scene", {"action": "create", "path": "res://world.tscn", "class": "Node3D", "expected_sha256": "", "operations": [
            {"op": "add", "name": "Mesh", "class": "MeshInstance3D", "properties": {"mesh": {"$new": "BoxMesh"}, "material_override": {"$new": "StandardMaterial3D", "properties": {"shading_mode": 0, "albedo_color": {"$type": "Color", "value": [1, 0.05, 0.03, 1]}}}}},
            {"op": "add", "name": "Camera", "class": "Camera3D", "properties": {"position": {"$type": "Vector3", "value": [0, 0, 4]}, "current": True}}]})
        scene = project / "world.tscn"
        before = server.digest(scene)
        expect_error(lambda: server.dispatch("scene", {"action": "edit", "path": "res://world.tscn", "expected_sha256": before, "operations": [{"op": "set", "node": "Mesh", "property": "position", "value": "wrong type"}]}))
        assert server.digest(scene) == before
        server.dispatch("resource", {"action": "create", "path": "res://surface.tres", "class": "StandardMaterial3D", "properties": {"roughness": 0.4}, "expected_sha256": ""})
        server.dispatch("project", {"action": "settings", "values": {"application/run/main_scene": "res://world.tscn", "display/window/size/viewport_width": 320, "display/window/size/viewport_height": 240}})
        server.dispatch("files", {"action": "write", "path": "res://probe.gd", "text": "extends Node\nfunc value() -> int:\n\treturn 7\n", "expected_sha256": ""})
        poll(server.dispatch("job_start", {"kind": "validate", "script": "res://probe.gd"})["id"])
        expect_error(lambda: server.dispatch("execute", {"code": "var item = Node.new()\nitem.call(\"nonexistent_method\")\nitem.free()\nreturn true"}))
        motion = '''var animation = Animation.new()
animation.length = 1.0
var track = animation.add_track(Animation.TYPE_POSITION_3D)
animation.track_set_path(track, NodePath("Mesh"))
animation.position_track_insert_key(track, 0.0, Vector3.ZERO)
animation.position_track_insert_key(track, 1.0, Vector3(4, 0, 0))
var library = AnimationLibrary.new()
library.add_animation("move", animation)
var player = AnimationPlayer.new()
player.name = "Player"
context.scene.add_child(player)
player.owner = context.scene
player.add_animation_library("", library)
context.tree.root.add_child(context.scene)
player.play("move")
player.advance(0.5)
var x = context.scene.get_node("Mesh").position.x
var skeleton = Skeleton3D.new()
skeleton.add_bone("Root")
skeleton.set_bone_rest(0, Transform3D.IDENTITY)
var bones = skeleton.get_bone_count()
skeleton.free()
return {"animated_x": x, "bones": bones}'''
        result = server.dispatch("execute", {"path": "res://world.tscn", "code": motion})
        assert abs(result["animated_x"] - 2.0) < 0.01 and result["bones"] == 1, result
        physics = '''var body = RigidBody3D.new()
body.position.y = 5.0
var collision = CollisionShape3D.new()
collision.shape = SphereShape3D.new()
body.add_child(collision)
context.tree.root.add_child(body)
for index in range(20):
    await context.tree.physics_frame
var moved = body.position.y < 4.99
body.queue_free()
return {"gravity": moved}'''
        assert server.dispatch("execute", {"code": physics})["gravity"]
        points = struct.pack("<9f", -1, 0, 0, 1, 0, 0, 0, 1, 0)
        gltf = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(points), "uri": "data:application/octet-stream;base64," + base64.b64encode(points).decode()}], "bufferViews": [{"buffer": 0, "byteLength": len(points)}], "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [-1, 0, 0], "max": [1, 1, 0]}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}], "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
        server.dispatch("files", {"action": "write", "path": "res://triangle.gltf", "text": json.dumps(gltf), "expected_sha256": ""})
        poll(server.dispatch("job_start", {"kind": "import"})["id"])
        assert server.dispatch("execute", {"code": "return {\"imported\": load(\"res://triangle.gltf\") is PackedScene}"})["imported"]
        assert server.dispatch("api", {"class": "Animation", "member": "track_insert_key"})["methods"]["count"] > 0
        assert server.dispatch("api", {"class": "@globals", "member": "lerp"})["functions"]["count"] > 0
        presets = '[preset.0]\nname="Check pack"\nplatform="Linux"\nrunnable=true\nexport_filter="all_resources"\ninclude_filter=""\nexclude_filter="frames/*"\nexport_path=""\n[preset.0.options]\n'
        server.dispatch("files", {"action": "write", "path": "res://export_presets.cfg", "text": presets, "expected_sha256": ""})
        poll(server.dispatch("job_start", {"kind": "export", "preset": "Check pack", "export_mode": "pack", "output": "res://build/check.pck"})["id"])
        assert (project / "build/check.pck").stat().st_size > 100
        print("Scenes, resources, script errors, animation, skeleton, physics, glTF import and engine API: OK", flush=True)
        server.dispatch("editor", {"action": "install"})
        editor = server.dispatch("job_start", {"kind": "editor", "headless": not graphics})
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    server.editor_request("status")
                    break
                except (ValueError, RuntimeError, OSError):
                    state = server.dispatch("job_status", {"id": editor["id"]})
                    if not state["running"] or time.monotonic() > deadline:
                        raise RuntimeError(state)
                    time.sleep(0.1)
            server.dispatch("project", {"action": "connect", "path": str(project), "mode": "editor"})
            paths = server.dispatch("execute", {"code": "return {\"self_contained\": context.editor.get_editor_paths().is_self_contained(), \"config\": context.editor.get_editor_paths().get_config_dir()}"})
            assert paths["self_contained"] and str(root) in paths["config"], paths
            server.dispatch("scene", {"action": "open", "path": "res://world.tscn"})
            server.dispatch("scene", {"action": "edit", "operations": [{"op": "add", "name": "UndoRoot", "class": "Node3D"}, {"op": "add", "parent": "UndoRoot", "name": "Child", "class": "Node3D"}]})
            server.dispatch("scene", {"action": "edit", "operations": [{"op": "remove", "node": "UndoRoot"}]})
            code = 'var history = context.undo.get_history_undo_redo(context.undo.get_object_history_id(context.scene))\nhistory.undo()\nreturn context.scene.get_node("UndoRoot/Child").owner == context.scene'
            assert server.dispatch("execute", {"code": code})
            server.dispatch("scene", {"action": "save"})
            for kind in ("dap", "lsp"):
                initialized = server.dispatch("protocol", {"action": "connect", "protocol": kind})
                assert initialized.get("success", True), initialized
            symbols = server.dispatch("protocol", {"action": "request", "protocol": "lsp", "method": "textDocument/documentSymbol", "arguments": {"textDocument": {"uri": (project / "probe.gd").as_uri()}}})
            assert "result" in symbols, symbols
            if graphics:
                result = server.dispatch("editor", {"action": "preview", "dimension": "3d", "max_side": 320})
                assert len(base64.b64decode(result["image_png"])) > 100
            print("Editor authentication, project binding, undo ownership, DAP and LSP: OK", flush=True)
        finally:
            for connection in server.PROTOCOLS.values():
                connection.close()
            server.PROTOCOLS.clear()
            server.dispatch("job_stop", {"id": editor["id"], "confirm_discard": True})
        server.dispatch("project", {"action": "connect", "path": str(project), "mode": "files"})
        if graphics:
            shader = {"$new": "ShaderMaterial", "properties": {"shader": {"$new": "Shader", "properties": {"code": "shader_type spatial; render_mode unshaded; void fragment() { ALBEDO = vec3(1.0, 0.05, 0.03); }"}}}}
            server.dispatch("scene", {"action": "edit", "path": "res://world.tscn", "expected_sha256": server.digest(scene), "operations": [{"op": "set", "node": "Mesh", "property": "material_override", "value": shader}]})
            render = server.dispatch("job_start", {"kind": "render", "scene": "res://world.tscn", "output": "res://frames/frame.png", "frames": 3, "fps": 30})
            poll(render["id"], 60)
            frames = sorted((project / "frames").glob("*.png"))
            assert len(frames) == 3, frames
            local = "res://" + frames[1].relative_to(project).as_posix()
            result = server.dispatch("execute", {"code": 'var image = Image.load_from_file(' + json.dumps(local) + ')\nvar count = 0\nfor y in range(image.get_height()):\n    for x in range(image.get_width()):\n        var color = image.get_pixel(x, y)\n        if color.r > 0.4 and color.r > color.g * 2:\n            count += 1\nreturn {"red_pixels": count, "width": image.get_width(), "height": image.get_height()} '})
            assert result["red_pixels"] > 100 and result["width"] == 320, result
            assert server.dispatch("image", {"path": local})["mime"] == "image/png"
            print("GPU viewport preview, custom spatial shader and actual 3D PNG render content: OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--graphics", action="store_true")
    args = parser.parse_args()
    try:
        regressions()
        if args.live or args.graphics:
            live(args.graphics)
    finally:
        for connection in server.PROTOCOLS.values():
            connection.close()
        for job in server.JOBS.values():
            server.stop_process(job["process"])
        server.SCRATCH.cleanup()
