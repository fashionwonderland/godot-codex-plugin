@tool
extends EditorPlugin

const Ops = preload("operations.gd")
const CONNECTION = "res://.godot/studio_link/connection.json"
var server := TCPServer.new()
var peers: Array = []
var token := ""
var busy := false
var enabled := false

func _enter_tree() -> void:
	if FileAccess.file_exists(CONNECTION):
		var previous: Variant = JSON.parse_string(FileAccess.get_file_as_string(CONNECTION))
		if previous is Dictionary and OS.is_process_running(int(previous.get("pid", 0))):
			push_warning("Studio Link already belongs to a running editor for this project")
			return
	var error := server.listen(0, "127.0.0.1")
	if error != OK:
		push_error("Studio Link could not open a local port: " + error_string(error))
		return
	token = Crypto.new().generate_random_bytes(32).hex_encode()
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(CONNECTION.get_base_dir()))
	var file := FileAccess.open(CONNECTION, FileAccess.WRITE)
	if file == null:
		server.stop()
		return
	file.store_string(JSON.stringify({"port": server.get_local_port(), "token": token, "pid": OS.get_process_id(), "project": ProjectSettings.globalize_path("res://"), "version": Engine.get_version_info()}))
	file.close()
	FileAccess.set_unix_permissions(CONNECTION, FileAccess.UNIX_READ_OWNER | FileAccess.UNIX_WRITE_OWNER)
	enabled = true
	set_process(true)

func _exit_tree() -> void:
	set_process(false)
	server.stop()
	for client in peers:
		client.peer.disconnect_from_host()
	peers.clear()
	if enabled and FileAccess.file_exists(CONNECTION):
		var current: Variant = JSON.parse_string(FileAccess.get_file_as_string(CONNECTION))
		if current is Dictionary and current.get("token") == token:
			DirAccess.remove_absolute(ProjectSettings.globalize_path(CONNECTION))

func _process(_delta: float) -> void:
	if not enabled:
		return
	if server.is_connection_available():
		var peer := server.take_connection()
		if peers.size() >= 4:
			peer.disconnect_from_host()
		else:
			peers.append({"peer": peer, "buffer": PackedByteArray(), "opened": Time.get_ticks_msec()})
	for index in range(peers.size() - 1, -1, -1):
		var client: Dictionary = peers[index]
		var peer: StreamPeerTCP = client.peer
		peer.poll()
		if peer.get_status() != StreamPeerTCP.STATUS_CONNECTED or Time.get_ticks_msec() - int(client.opened) > 30000:
			peer.disconnect_from_host()
			peers.remove_at(index)
			continue
		var count := mini(peer.get_available_bytes(), 1048576)
		if count > 0:
			var packet := peer.get_data(count)
			if packet[0] != OK:
				peer.disconnect_from_host()
				peers.remove_at(index)
				continue
			client.buffer.append_array(packet[1])
		if client.buffer.size() > 16777216:
			peer.disconnect_from_host()
			peers.remove_at(index)
			continue
		var end: int = client.buffer.find(10)
		if end >= 0:
			var request: Variant = JSON.parse_string(client.buffer.slice(0, end).get_string_from_utf8())
			peers.remove_at(index)
			_answer(peer, request)

func _answer(peer: StreamPeerTCP, request: Variant) -> void:
	var result: Dictionary
	if not request is Dictionary or request.get("token") != token:
		result = Ops.failure("Authentication failed")
	elif busy:
		result = Ops.failure("The editor is busy. Inspect its state before retrying a write.")
	else:
		busy = true
		result = await _dispatch(str(request.get("method", "")), request.get("params", {}))
		busy = false
	var response := {"id": request.get("id") if request is Dictionary else null, "response": result}
	peer.put_data((JSON.stringify(response) + "\n").to_utf8_buffer())
	peer.disconnect_from_host()

func _dispatch(method: String, data: Dictionary) -> Dictionary:
	var scene := EditorInterface.get_edited_scene_root()
	match method:
		"status":
			var selected := []
			for node in EditorInterface.get_selection().get_selected_nodes():
				selected.append(str(scene.get_path_to(node)) if scene != null else str(node.name))
			var settings := EditorInterface.get_editor_settings()
			return Ops.success({"project": ProjectSettings.globalize_path("res://"), "scene": scene.scene_file_path if scene != null else "", "open_scenes": Array(EditorInterface.get_open_scenes()), "unsaved_scenes": Array(EditorInterface.get_unsaved_scenes()), "selected": selected, "playing": EditorInterface.is_playing_scene(), "dap_port": settings.get_setting("network/debug_adapter/remote_port"), "lsp_port": settings.get_setting("network/language_server/remote_port")})
		"scene":
			var action := str(data.get("action", "inspect"))
			if action == "create":
				var path := str(data.get("path", ""))
				var kind := str(data.get("class", "Node3D"))
				if not ClassDB.class_exists(kind) or not ClassDB.is_parent_class(kind, "Node") or not ClassDB.can_instantiate(kind):
					return Ops.failure("Invalid scene root class")
				var root: Node = ClassDB.instantiate(kind)
				root.name = str(data.get("name", "Scene"))
				var result := Ops.edit_scene(root, data.get("operations", []))
				if result.ok:
					var packed := PackedScene.new()
					var error := packed.pack(root)
					result = Ops.save_resource(packed, path, data.get("expected_sha256", "")) if error == OK else Ops.failure(error_string(error))
				root.free()
				if result.ok:
					EditorInterface.open_scene_from_path(path)
				return result
			if action == "open":
				var path := str(data.get("path", ""))
				if Ops.project_path(path).is_empty():
					return Ops.failure("Invalid scene path")
				EditorInterface.open_scene_from_path(path)
				return Ops.success({"opened": path})
			if scene == null:
				return Ops.failure("No scene is open in the editor")
			if data.has("path") and not str(data.path).is_empty() and data.path != scene.scene_file_path:
				return Ops.failure("This is not the active editor scene. Open it explicitly first.")
			if action == "inspect":
				return Ops.success(Ops.inspect_node(scene, int(data.get("depth", 5)), bool(data.get("properties", false)), [1000]))
			if action == "edit":
				var result := Ops.edit_scene(scene, data.get("operations", []), get_undo_redo())
				if result.ok:
					EditorInterface.mark_scene_as_unsaved()
				return result
			if action == "save":
				var error := EditorInterface.save_scene()
				return Ops.success({"saved": true}) if error == OK else Ops.failure(error_string(error))
			return Ops.failure("Use execute with editor undo support for other scene operations")
		"execute":
			var result := await Ops.execute(str(data.get("code", "")), {"tree": get_tree(), "scene": scene, "editor": EditorInterface, "undo": get_undo_redo()})
			if scene != null and data.get("mutates", true):
				EditorInterface.mark_scene_as_unsaved()
			return result
		"preview":
			EditorInterface.set_main_screen_editor("2D" if data.get("dimension", "3d") == "2d" else "3D")
			var viewport: Viewport = EditorInterface.get_editor_viewport_2d() if data.get("dimension", "3d") == "2d" else EditorInterface.get_editor_viewport_3d(int(data.get("index", 0)))
			await RenderingServer.frame_post_draw
			var image := viewport.get_texture().get_image()
			var size := int(data.get("max_side", 1024))
			if maxi(image.get_width(), image.get_height()) > size:
				var ratio := float(size) / maxi(image.get_width(), image.get_height())
				image.resize(maxi(1, roundi(image.get_width() * ratio)), maxi(1, roundi(image.get_height() * ratio)))
			return Ops.success(image)
		"scan":
			EditorInterface.get_resource_filesystem().scan()
			return Ops.success({"scan_requested": true})
	return Ops.failure("Unknown editor operation")
