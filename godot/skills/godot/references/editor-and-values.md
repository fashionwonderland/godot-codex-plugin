# Sessions and typed values

## Connect to an editor

`project {action: connect, path: absolute_folder, mode: files}` connects disk operations. `editor {action: install}` copies the bundled Studio Link addon into addons/studio_link and enables only that addon in project.godot. It refuses to overwrite differing existing addon files.

Open the editor with an owned editor job, or enable Studio Link in an already open editor's Project Settings > Plugins. Reconnect the same project with mode=editor. Installation does not restart another editor. The private connection descriptor is under .godot/studio_link and binds a random token to a loopback port, project and editor process. One editor owns the bridge per project.

Call editor status before editing. The scene tool refuses to edit a path other than the active scene. Use scene action=open explicitly to change tabs. Common live scene edits use the editor's undo manager and remain unsaved until scene action=save. A lost response means a write may already have happened: inspect the scene before retrying.

## Scene operations

Actions are objects in the scene operations array:

- add uses parent (default "."), class, name and optional properties. New nodes receive the scene root as owner so they persist when packed.
- set uses node (a root-relative NodePath), property and value.
- remove uses node and is undoable in editor mode. Root removal is refused.

Use execute for reparenting, renaming, instancing imported scenes, signal connections, arbitrary method calls and full-engine operations. For a live mutation, create an action with context.undo and record both do and undo methods/properties. Raw execute code does not automatically create an undo action.

For a new unsaved editor scene, use the native EditorInterface API through execute. PackedScene scenes and instanced children must keep correct ownership. Do not flatten imported scene instances merely to edit an override.

## JSON values

Numbers, strings, arrays and dictionaries pass through. Use tagged values for Godot types:

- {"$type":"Vector3","value":[1,2,3]}
- {"$type":"Color","value":[0.8,0.2,0.1,1]}
- {"$type":"NodePath","value":"Mesh:position"}
- {"$resource":"res://materials/surface.tres"}
- {"$new":"BoxMesh","properties":{"size":{"$type":"Vector3","value":[2,1,1]}}}

Inspection returns native values as a $type plus literal; that representation can be passed back to structured property editing. Resource references should use $resource. Inspect enum values and expected property types with api instead of guessing numeric values.

## Script context

execute receives a function body. context.scene is an optional loaded scene in files mode or the unsaved active editor scene in editor mode. context.tree is its SceneTree. context.editor and context.undo are present only in editor mode. Await is available. Return a serializable value or Image. Keep operations bounded; use asynchronous engine jobs for running a game or producing long renders.

A files-mode execute scene is not automatically saved. Use PackedScene.pack and ResourceSaver when the task calls for saving. The standard scene/resource tools provide hash-checked atomic saves for ordinary edits. Execute is native project code with filesystem and OS permissions, not a sandbox or automatic transaction.
