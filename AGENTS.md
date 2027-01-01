This is a Blood workspace (`workspace.blood` pins compiler 0.0.30): a pure-Blood 2D
game engine in `engine/` plus examples (`examples/headless`, `examples/native`).
Run `blood guide` for syntax/laws and `blood guide std` for typed stdlib signatures.
Before writing a helper, check `blood pkg search <kw>` and `blood map --sig 'std.*<kw>*'`.

- `blood test engine` — core unit tests (pure, no window/GPU needed).
- `blood test headless` — deterministic end-to-end simulation test.
- `blood check` / `blood lint` — workspace type-check and style.
- `blood run headless.main` — console demo of the loop.
- `blood run native.main` — window demo; needs Blood's `ui` system libraries
  (Vulkan/wgpu-native etc., see top-level README) and `blood pkg lock` first.

Keep `engine/` pure: no host services (`std.sys.*`), no `ui` references, no FFI.
Platform code goes in examples/backends. Tests live in sibling `*_tests.blood` files;
test names must not collide with `fn` names in the same namespace.
