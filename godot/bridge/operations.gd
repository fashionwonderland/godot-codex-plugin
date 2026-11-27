extends RefCounted

const Capture = preload("capture.gd")
static var decode_error := ""

static func failure(message: String) -> Dictionary:
	return {"ok": false, "error": message}

static func success(value: Variant = null) -> Dictionary:
	return {"ok": true, "result": encode(value)}

static func project_path(value: String) -> String:
	if not value.begins_with("res://"):
		return ""
	var root := ProjectSettings.globalize_path("res://").simplify_path().trim_suffix("/")
	var absolute := ProjectSettings.globalize_path(value).simplify_path()
	if absolute != root and not absolute.begins_with(root + "/"):
		return ""
	return absolute

static func decode(value: Variant) -> Variant:
	if value is Array:
		return value.map(decode)
	if not value is Dictionary:
		return value
	if value.has("$resource"):
		var path := project_path(str(value["$resource"]))
		var resource: Resource = load(path) if not path.is_empty() else null
		if resource == null:
			decode_error = "Resource could not be loaded: " + str(value["$resource"])
		return resource
	if value.has("$type"):
		var kind := str(value["$type"])
		var types := ["Vector2", "Vector2i", "Vector3", "Vector3i", "Vector4", "Vector4i", "Color", "Quaternion", "Rect2", "Rect2i", "AABB", "Basis", "Transform2D", "Transform3D", "Plane", "NodePath", "StringName", "PackedByteArray", "PackedInt32Array", "PackedInt64Array", "PackedFloat32Array", "PackedFloat64Array", "PackedStringArray", "PackedVector2Array", "PackedVector3Array", "PackedVector4Array", "PackedColorArray"]
		if kind not in types:
			decode_error = "Unknown Variant type: " + kind
			return null
		if value.has("literal"):
			var literal := str(value.literal)
			if not literal.begins_with(kind + "(") or not literal.ends_with(")"):
				decode_error = "Invalid typed literal"
				return null
			var decoded: Variant = str_to_var(literal)
			if decoded == null:
				decode_error = "Could not decode typed literal"
			return decoded
		var raw: Variant = value.get("value", [])
		var items: Array = raw if raw is Array else [raw]
		var args := PackedStringArray()
		for item in items:
			args.append(var_to_str(decode(item)))
		var decoded: Variant = str_to_var(kind + "(" + ", ".join(args) + ")")
		if decoded == null:
			decode_error = "Invalid constructor values for " + kind
		return decoded
	if value.has("$new"):
		var kind := str(value["$new"])
		if not ClassDB.class_exists(kind) or not ClassDB.is_parent_class(kind, "Resource") or not ClassDB.can_instantiate(kind):
			decode_error = "Invalid Resource class: " + kind
			return null
		var resource: Resource = ClassDB.instantiate(kind)
		for key in value.get("properties", {}):
			var checked := checked_property(resource, str(key), decode(value.properties[key]))
			if not checked.ok:
				decode_error = str(checked.error)
				return null
			resource.set(key, checked.value)
		return resource
	var result := {}
	for key in value:
		result[key] = decode(value[key])
	return result

static func encode(value: Variant, depth: int = 0) -> Variant:
	if value == null:
		return null
	if depth > 10:
		return "<depth limit>"
	if value is Image:
		return {"image_png": Marshalls.raw_to_base64(value.save_png_to_buffer())}
	if value is Node:
		return {"class": value.get_class(), "name": str(value.name), "instance_id": value.get_instance_id()}
	if value is Resource:
		return {"class": value.get_class(), "path": value.resource_path, "instance_id": value.get_instance_id()}
	if value is Object:
		return {"class": value.get_class(), "instance_id": value.get_instance_id()}
	if value is Dictionary:
		var result := {}
		for key in value:
			result[str(key)] = encode(value[key], depth + 1)
		return result
	if value is Array:
		var result := []
		for item in value:
			result.append(encode(item, depth + 1))
		return result
	var kind := typeof(value)
	if kind in [TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_FLOAT, TYPE_STRING]:
		return value
	if kind in [TYPE_STRING_NAME, TYPE_NODE_PATH]:
		return str(value)
	return {"$type": type_string(kind), "literal": var_to_str(value)}

static func inspect_node(node: Node, remaining: int, properties: bool, budget: Array) -> Dictionary:
	budget[0] -= 1
	var result := {"name": str(node.name), "class": node.get_class(), "children": [], "child_count": node.get_child_count()}
	if properties:
		var values := {}
		for item in node.get_property_list():
			if int(item.usage) & PROPERTY_USAGE_STORAGE:
				values[str(item.name)] = encode(node.get(item.name))
		result["properties"] = values
	if remaining > 0:
		for child in node.get_children():
			if budget[0] <= 0:
				result["truncated"] = true
				break
			result.children.append(inspect_node(child, remaining - 1, properties, budget))
	return result

static func property_exists(object: Object, key: String) -> bool:
	for item in object.get_property_list():
		if str(item.name) == key:
			return true
	return false

static func checked_property(object: Object, key: String, value: Variant) -> Dictionary:
	if not decode_error.is_empty():
		return failure(decode_error)
	for item in object.get_property_list():
		if str(item.name) != key:
			continue
		var expected := int(item.type)
		if expected == TYPE_NIL or typeof(value) == expected:
			if expected == TYPE_OBJECT and value != null and not str(item.class_name).is_empty():
				var compatible := false
				for kind in str(item.class_name).split(","):
					compatible = compatible or value.is_class(kind.strip_edges())
				if not compatible:
					return failure("Incompatible Resource class for " + key)
			return {"ok": true, "value": value}
		if expected == TYPE_OBJECT and value == null:
			return {"ok": true, "value": null}
		if expected == TYPE_FLOAT and typeof(value) == TYPE_INT:
			return {"ok": true, "value": float(value)}
		if expected == TYPE_INT and typeof(value) == TYPE_FLOAT and is_finite(value) and value == int(value):
			return {"ok": true, "value": int(value)}
		if expected == TYPE_NODE_PATH and value is String:
			return {"ok": true, "value": NodePath(value)}
		if expected == TYPE_STRING_NAME and value is String:
			return {"ok": true, "value": StringName(value)}
		return failure("Property " + key + " expects " + type_string(expected) + ", got " + type_string(typeof(value)))
	return failure("Unknown property: " + key)

static func reject_edit(message: String, created: Array) -> Dictionary:
	for node in created:
		if is_instance_valid(node):
			node.free()
	return failure(message)

static func edit_scene(root: Node, actions: Array, undo: Variant = null) -> Dictionary:
	decode_error = ""
	var planned := []
	var created := []
	var nodes := {".": root}
	var collect := [root]
	while not collect.is_empty():
		var node: Node = collect.pop_back()
		nodes[str(root.get_path_to(node))] = node
		collect.append_array(node.get_children())
	for action in actions:
		if not action is Dictionary:
			return reject_edit("Each scene action must be an object", created)
		var op := str(action.get("op", ""))
		var path := str(action.get("node", "."))
		if op == "add":
			var parent_path := str(action.get("parent", "."))
			var parent: Node = nodes.get(parent_path)
			var kind := str(action.get("class", "Node"))
			var title := str(action.get("name", kind))
			if parent == null or not ClassDB.class_exists(kind) or not ClassDB.is_parent_class(kind, "Node") or not ClassDB.can_instantiate(kind):
				return reject_edit("Invalid parent or node class for add", created)
			if title.is_empty() or title != title.validate_node_name():
				return reject_edit("Invalid node name", created)
			var child_path := title if parent_path == "." else parent_path + "/" + title
			if nodes.has(child_path):
				return reject_edit("Node already exists: " + child_path, created)
			var child: Node = ClassDB.instantiate(kind)
			child.name = title
			created.append(child)
			nodes[child_path] = child
			planned.append({"op": op, "node": child, "parent": parent})
			for key in action.get("properties", {}):
				if str(key) in ["name", "owner"]:
					return reject_edit("Use the explicit node name; ownership is assigned by the scene operation", created)
				var checked := checked_property(child, str(key), decode(action.properties[key]))
				if not checked.ok:
					return reject_edit(str(checked.error), created)
				planned.append({"op": "set", "node": child, "key": str(key), "value": checked.value, "old": child.get(key)})
		elif op == "set":
			var target: Node = nodes.get(path)
			var key := str(action.get("property", ""))
			if target == null or not property_exists(target, key) or key in ["name", "owner"]:
				for orphan in created:
					orphan.free()
				return failure("Unknown node/property or structural property: " + path + ":" + key)
			var checked := checked_property(target, key, decode(action.get("value")))
			if not checked.ok:
				return reject_edit(str(checked.error), created)
			planned.append({"op": op, "node": target, "key": key, "value": checked.value, "old": target.get(key)})
		elif op == "remove":
			var target: Node = nodes.get(path)
			if target == null or target == root or target in created:
				for orphan in created:
					orphan.free()
				return failure("Cannot remove this node")
			var owners := []
			var descendants := [target]
			while not descendants.is_empty():
				var child: Node = descendants.pop_back()
				owners.append({"node": child, "owner": child.owner})
				descendants.append_array(child.get_children())
			planned.append({"op": op, "node": target, "parent": target.get_parent(), "index": target.get_index(), "owners": owners})
			for key in nodes.keys():
				if key == path or str(key).begins_with(path + "/"):
					nodes.erase(key)
		else:
			for orphan in created:
				orphan.free()
			return failure("Unknown scene action: " + op)
	if undo != null:
		undo.create_action("Edit scene", UndoRedo.MERGE_DISABLE, root)
	for action in planned:
		var node: Node = action.node
		if action.op == "add":
			if undo != null:
				undo.add_do_method(action.parent, "add_child", node)
				undo.add_do_method(node, "set_owner", root)
				undo.add_undo_method(action.parent, "remove_child", node)
				undo.add_do_reference(node)
			else:
				action.parent.add_child(node)
				node.owner = root
		elif action.op == "set":
			if undo != null:
				undo.add_do_property(node, action.key, action.value)
				undo.add_undo_property(node, action.key, action.old)
			else:
				node.set(action.key, action.value)
		elif action.op == "remove":
			if undo != null:
				undo.add_do_method(action.parent, "remove_child", node)
				undo.add_undo_method(action.parent, "add_child", node)
				undo.add_undo_method(action.parent, "move_child", node, action.index)
				for entry in action.owners:
					undo.add_undo_method(entry.node, "set_owner", entry.owner)
				undo.add_undo_reference(node)
			else:
				action.parent.remove_child(node)
				node.free()
	if undo != null:
		undo.commit_action()
	return success({"applied": actions.size(), "scene": inspect_node(root, 3, false, [500])})

static func execute(code: String, context: Dictionary) -> Dictionary:
	var script := GDScript.new()
	var source := "extends RefCounted\nfunc run(context: Dictionary):\n"
	for line in code.split("\n"):
		var stripped := line.lstrip(" \t")
		var indent := line.left(line.length() - stripped.length()).replace("\t", "    ")
		source += "    " + indent + stripped + "\n"
	var capture := Capture.new()
	OS.add_logger(capture)
	script.source_code = source
	var error := script.reload()
	if error != OK:
		OS.remove_logger(capture)
		return failure("GDScript compilation failed: " + error_string(error) + ": " + JSON.stringify(capture.snapshot()))
	var object: RefCounted = script.new()
	var result: Variant = await object.run(context)
	OS.remove_logger(capture)
	var errors := capture.snapshot()
	if not errors.is_empty():
		return failure("GDScript logged errors; inspect state before retrying: " + JSON.stringify(errors))
	return success(result)

static func save_resource(resource: Resource, path: String, expected: String) -> Dictionary:
	var absolute: String = project_path(path)
	if absolute.is_empty():
		return failure("Invalid output resource path")
	var current := FileAccess.get_sha256(absolute) if FileAccess.file_exists(absolute) else ""
	if current != expected:
		return failure("File changed while preparing this edit")
	var error := DirAccess.make_dir_recursive_absolute(absolute.get_base_dir())
	if error != OK:
		return failure(error_string(error))
	var temporary := absolute.get_basename() + ".studio-" + str(OS.get_process_id()) + "." + absolute.get_extension()
	error = ResourceSaver.save(resource, temporary)
	if error == OK:
		current = FileAccess.get_sha256(absolute) if FileAccess.file_exists(absolute) else ""
		if current != expected:
			DirAccess.remove_absolute(temporary)
			return failure("File changed before saving this edit")
		error = DirAccess.rename_absolute(temporary, absolute)
	if error != OK:
		DirAccess.remove_absolute(temporary)
		return failure(error_string(error))
	return success({"path": path, "sha256": FileAccess.get_sha256(absolute)})
