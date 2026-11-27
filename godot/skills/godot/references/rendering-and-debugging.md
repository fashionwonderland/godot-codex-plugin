# Rendering, animation, simulation and release

## Preview the real result

A headless engine uses the dummy graphics backend. It can validate scene structure and many CPU/physics operations, but it cannot prove correct materials, lighting, shadows, particles or GPU shaders. Use execute with graphics=true for an isolated graphics-enabled script, editor preview for the actual 2D/3D viewport, or a render job for game frames.

Render jobs use a PNG frame sequence or AVI output, explicit frame count and fixed FPS. Returned job completion needs exit-code and log checks, plus opening representative frame images with image. Check actual dimensions and content, not only file existence. Use deliberate output folders because frame sequences can be large. Runtime input, physics ticks and animation timing can differ from editor preview.

Animation uses AnimationLibrary and AnimationPlayer/AnimationTree, with real node/property paths. For 3D transforms prefer the dedicated position/rotation/scale track types where appropriate. Validate transition paths, blended poses, loop seams, root motion, skeleton rests and imported retargeting. Tween behavior requires actual tree frames. Make sure the target animation library is assigned to its player before claiming it plays.

For GPU work, choose Forward+, Mobile or Compatibility based on the task and target hardware; do not silently change an existing project's renderer to make one effect appear. The preview helpers default to Compatibility for broad local support. Other renderers can be selected with job extra_args or explicit native graphics scripts. Modern renderer-only features need their actual backend tested.

## Debug and profile

Use bounded run jobs and incremental logs. A zero exit code can coexist with script errors, so inspect SCRIPT ERROR, ERROR and relevant warnings. Validate the specific behavior with engine assertions or data returned by execute. For deterministic physics checks, step physics_frame and record positions/contacts instead of inspecting only the initial scene.

Native debugger integrations are available through the engine command line. Use the installed engine --help and official documentation for --debug, --remote-debug, --dap-port, --lsp-port, --profiling and --gpu-profile. An editor job can receive extra_args for a chosen local debug port. Editor jobs return their owned DAP and LSP ports. Use protocol with the editor job id and protocol=dap or lsp to initialize the native connection, issue requests and read events. DAP supports native setBreakpoints, launch/attach, configurationDone, threads, stackTrace, scopes, variables, evaluate, continue and stepping commands according to the returned capabilities. LSP supports native document and language requests. Check installed-engine capabilities and events rather than assuming every optional request is supported. Closing the protocol connection is separate from stopping the editor.

Read Performance and RenderingServer monitors over a representative interval. Separate import/compilation cost from frame cost, and CPU from GPU cost. RenderingDevice, compute, compositor and XR features can be platform-dependent. Do not install external profiling tools or platform SDKs without the owner's request.

## Export

Inspect export_presets.cfg and installed engine templates. Use an existing named preset and a project output path with an export job. Export templates, signing credentials, .NET or mobile/web SDKs can be missing; report the actual prerequisite. Test the produced artifact when the environment supports it. Keep secrets out of presets, logs and archives. Exporting locally does not authorize publishing, uploading or changing a store account.

On cancellation, stop only owned jobs. Stopping a game or isolated worker is different from closing an editor with unsaved scenes. An opened editor is preserved when the MCP connection closes. Use explicit owner confirmation before stopping that editor job.
