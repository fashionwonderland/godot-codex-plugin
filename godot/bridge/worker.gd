extends SceneTree

var ops: Script
var output := ""

func _initialize() -> void:
	ops = load(get_script().resource_path.get_base_dir().path_join("operations.gd"))
	_run.call_deferred()

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(2)
		return
	var job: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
	if not job is Dictionary:
		quit(2)
		return
	output = str(job.output)
	var data: Dictionary = job.get("params", {})
	var result: Dictionary
	match str(job.method):
		"project":
			var values := {}
			for item in ProjectSettings.get_property_list():
				var key := str(item.name)
				if key.begins_with(str(data.get("prefix", "application/"))):
					values[key] = ops.encode(ProjectSettings.get_setting(key))
			result = ops.success({"settings": values, "features": ProjectSettings.get_setting("application/config/features", []), "version": Engine.get_version_info()})
		"settings":
			ops.decode_error = ""
			var values := {}
			for key in data.get("values", {}):
				values[key] = ops.decode(data.values[key])
			if not ops.decode_error.is_empty():
				_finish(ops.failure(ops.decode_error))
				return
			for key in values:
				ProjectSettings.set_setting(key, values[key])
			var error := ProjectSettings.save()
			result = ops.success({"saved": true}) if error == OK else ops.failure(error_string(error))
		"bridge_enable":
			var config := ConfigFile.new()
			var error := config.load("res://project.godot")
			if error == OK:
				var enabled: PackedStringArray = config.get_value("editor_plugins", "enabled", PackedStringArray())
				var path := "res://addons/studio_link/plugin.cfg"
				if path not in enabled:
					enabled.append(path)
				config.set_value("editor_plugins", "enabled", enabled)
				error = config.save("res://project.godot")
			result = ops.success({"enabled": true}) if error == OK else ops.failure(error_string(error))
		"scene", "execute":
			var scene: Node = null
			var scene_path := str(data.get("path", ""))
			if str(data.get("action", "")) == "create":
				var kind := str(data.get("class", "Node3D"))
				if not ClassDB.class_exists(kind) or not ClassDB.is_parent_class(kind, "Node") or not ClassDB.can_instantiate(kind):
					_finish(ops.failure("Invalid scene root class"))
					return
				scene = ClassDB.instantiate(kind)
				scene.name = str(data.get("name", "Scene"))
			elif not scene_path.is_empty():
				var absolute: String = ops.project_path(scene_path)
				var packed := load(absolute) as PackedScene if not absolute.is_empty() else null
				if packed == null:
					_finish(ops.failure("Scene could not be loaded"))
					return
				scene = packed.instantiate()
			if job.method == "execute":
				result = await ops.execute(str(data.get("code", "")), {"tree": self, "scene": scene, "editor": null, "undo": null})
			elif scene == null:
				result = ops.failure("A scene path is required")
			elif data.get("action", "inspect") == "inspect":
				result = ops.success(ops.inspect_node(scene, int(data.get("depth", 5)), bool(data.get("properties", false)), [1000]))
			else:
				result = ops.edit_scene(scene, data.get("operations", []))
				if result.ok:
					var packed := PackedScene.new()
					var error := packed.pack(scene)
					result = ops.save_resource(packed, scene_path, data.get("expected_sha256", "")) if error == OK else ops.failure(error_string(error))
			if scene != null and is_instance_valid(scene):
				scene.free()
		"resource":
			var path := str(data.get("path", ""))
			var absolute: String = ops.project_path(path)
			var resource: Resource
			if absolute.is_empty():
				_finish(ops.failure("Invalid resource path"))
				return
			if data.get("action", "inspect") == "create":
				var kind := str(data.get("class", "Resource"))
				if ClassDB.class_exists(kind) and ClassDB.is_parent_class(kind, "Resource") and ClassDB.can_instantiate(kind):
					resource = ClassDB.instantiate(kind)
			else:
				resource = load(absolute)
			if resource == null:
				result = ops.failure("Resource could not be created or loaded")
			elif data.get("action", "inspect") == "inspect":
				var values := {}
				for item in resource.get_property_list():
					if int(item.usage) & PROPERTY_USAGE_STORAGE:
						values[str(item.name)] = ops.encode(resource.get(item.name))
				result = ops.success({"class": resource.get_class(), "path": path, "properties": values})
			else:
				ops.decode_error = ""
				for key in data.get("properties", {}):
					var checked: Dictionary = ops.checked_property(resource, str(key), ops.decode(data.properties[key]))
					if not checked.ok:
						_finish(ops.failure(str(checked.error)))
						return
					resource.set(key, checked.value)
				result = ops.save_resource(resource, path, data.get("expected_sha256", ""))
		_:
			result = ops.failure("Unknown worker operation")
	_finish(result)

func _finish(result: Dictionary) -> void:
	var file := FileAccess.open(output, FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(result))
		file.close()
	quit(0 if result.get("ok", false) else 1)
