# Engine domains

Use `api` to inspect the installed version of the listed classes and their inherited members. These are routing anchors, not an exhaustive API list. Custom project classes and GDExtension classes are available through execute in the connected project.

| Work | Native anchors | Check that changes the result |
|---|---|---|
| Projects and scene composition | ProjectSettings, SceneTree, Node, PackedScene, ResourceLoader, ResourceSaver | Node ownership, resource paths/UIDs, autoload order, main scene and intended editor session |
| GDScript and C# | GDScript, Script, ScriptEditor, EditorInterface, ClassDB | Engine version, parser diagnostics, typed APIs, live unsaved code; C# needs the .NET edition and SDK |
| 2D scenes | Node2D, CanvasItem, Sprite2D, TileMapLayer, TileSet, Camera2D, CanvasLayer | Coordinate spaces, pivots, z order, filtering, texture scale and camera zoom |
| 3D worlds and assets | Node3D, MeshInstance3D, ArrayMesh, SurfaceTool, ImmediateMesh, MultiMesh, Camera3D | Local/global transforms, metres, basis scale, normals/tangents, winding, UVs and camera clipping |
| Lighting and rendering | WorldEnvironment, Environment, DirectionalLight3D, LightmapGI, VoxelGI, ReflectionProbe, RenderingServer, RenderingDevice | Renderer support, tone mapping, linear/sRGB data, actual GPU preview and performance |
| Materials and shaders | StandardMaterial3D, Shader, ShaderMaterial, VisualShader, CompositorEffect | Uniform types, render modes, depth/alpha, texture color space, shader compilation and renderer compatibility |
| Animation and cinematics | Animation, AnimationLibrary, AnimationPlayer, AnimationTree, AnimationNodeStateMachine, Tween | Track paths/types, loop boundaries, playback/root node, blend transitions, process mode and root motion |
| Skeletons and retargeting | Skeleton3D, Skin, BoneAttachment3D, SkeletonModifier3D, SkeletonIK3D | Imported rest pose, bone indices and names, local/global pose conventions, skin bind matrices and import overrides |
| VFX | GPUParticles2D, GPUParticles3D, CPUParticles2D, CPUParticles3D, ParticleProcessMaterial | Bounds, emission and lifetime, deterministic capture, trails and GPU-only features |
| Physics | CharacterBody2D, CharacterBody3D, RigidBody2D, RigidBody3D, CollisionShape2D, CollisionShape3D, PhysicsServer2D, PhysicsServer3D | Fixed physics ticks, shape dimensions, layers/masks, collision queries, body ownership and backend differences |
| Navigation | NavigationRegion2D, NavigationRegion3D, NavigationAgent2D, NavigationAgent3D, NavigationServer2D, NavigationServer3D | Baked data, region transforms, agent radius/height, avoidance and synchronization frames |
| UI and accessibility | Control, Container, Theme, StyleBox, RichTextLabel, SubViewportContainer | Anchors/offsets, container-managed layout, focus, input, DPI/stretch, minimum sizes and localization |
| Audio | AudioServer, AudioBusLayout, AudioStreamPlayer, AudioStreamPlayer2D, AudioStreamPlayer3D | Bus routing, gain units, stream imports, playback positions, effects and positional attenuation |
| Input and devices | InputMap, Input, InputEvent, InputEventAction, DisplayServer | Input action bindings, UI propagation, mouse capture, touch/controller paths and device-specific behavior |
| Networking and multiplayer | MultiplayerAPI, MultiplayerSpawner, MultiplayerSynchronizer, ENetMultiplayerPeer, WebSocketPeer, HTTPRequest | Authority, RPC modes, serialization, peer lifecycles, local test ports and server/client divergence |
| Saving and data | Resource, FileAccess, ConfigFile, JSON, ResourceUID | res:// versus user://, schema/version changes, stale writes and trusted deserialization |
| Localization | TranslationServer, Translation, TranslationDomain, TextServer | Translation extraction, plurals, font glyph coverage, shaping and RTL layout |
| XR | XRServer, XRInterface, XROrigin3D, XRCamera3D, XRController3D | Runtime/plugin/device requirements, origin scale, tracked poses and actual hardware validation |
| Editor tooling | EditorPlugin, EditorInterface, EditorUndoRedoManager, EditorImportPlugin, EditorExportPlugin | Active scene, unsaved state, correct undo history and never replaying a write after a lost connection |
| Profiling and debugging | Performance, Engine, RenderingServer, EngineDebugger | Monitors over time, CPU/GPU distinction, representative scene load and native debugger capabilities |
| Build and export | EditorExportPlugin, ProjectSettings, OS, Feature tags | Installed templates, preset configuration, platform SDKs, secrets excluded and actual exported application |

A native API can exist in a standard build while a platform, runtime, import plugin or device is unavailable. Report those requirements based on status, API discovery and the actual engine output.
