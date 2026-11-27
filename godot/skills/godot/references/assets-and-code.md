# Assets, extensions and code

## Asset Library

Search the official API using asset_search. The installed Godot version is included in the query. Read asset_details and preview_archive before proposing installation. Check title/id, author/source, engine version, license, addon root, native binaries, existing project dependencies and whether the extension actually solves the requested problem. Metadata is a compatibility claim, not a guarantee.

After the owner selects an asset, pass its exact id, a new res:// destination, the archive_subdir from the preview the archive_sha256 from the reviewed preview, and confirmed=true to asset_install. A common repository package contains addons/<name>; choose that subdirectory and destination res://addons/<name>. The installer validates paths, refuses symlinks and extraction limits, stages into a new folder and never overwrites an existing folder. It does not activate the extension.

The official library often supplies no archive hash. The installer reports the downloaded SHA-256 as an audit value, not proof of publisher authenticity. Use the owner-reviewed source, version and license. Other package hosts or unusually large archives may need a reviewed manual download. Do not silently substitute another extension or install suggested dependencies without a decision.

## Import pipelines

Keep original assets and stable res:// paths. Import with job_start kind=import, then read job_status and refresh the editor filesystem when connected. Inspect the imported Resource class and properties rather than assuming that every source format imports directly.

For 3D assets, prefer a maintained glTF/GLB interchange workflow where suitable. Check source scale and axes, naming, materials/textures, normals/tangents, skeleton rests, animation names and import overrides. Native .blend import additionally depends on a compatible Blender installation. Do not modify imported generated resources expecting them to survive reimport; use import settings, inherited scenes or external resources.

Texture color data and non-color maps need different handling. Check compression targets, mipmaps, normal map interpretation and filtering. Audio imports need their loop/stream settings verified. Fonts need the intended language glyphs and shaping. Image generation or external asset purchases need the owner's task authorization.

## Code

Use installed api signatures and the version-specific GDScript/shader documentation. Parse GDScript with job_start kind=validate and script=res://...; import the project when resources/global classes changed. Run the relevant scene and read logs. Parser success alone does not validate behavior.

For code displayed in an active editor buffer, inspect/reconcile unsaved text before replacing disk contents. A files write needs the hash from its latest read. Keep scene paths, resource UIDs, class_name declarations and autoload dependencies consistent.

The installed standard edition executes GDScript and shaders. C# documentation is present in the engine reference, but compiling/running C# requires a matching .NET editor, .NET SDK and platform support. Do not install or switch engine editions merely because a class page includes C# examples.

GDExtension code additionally requires its toolchain and ABI compatibility. Asset metadata and a successful import do not prove that native code is safe or works on every target platform.
