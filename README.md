# Blood Engine

**A 2D game engine written in [Blood](https://github.com/anomalyco/blood)** — the fast,
memory-safe systems language from the Anomaly team (the OpenCode creators). This repo turns
Blood into an engine you can learn from, hack on, and ship jam games with.

> Blood is early pre-alpha (no compatibility promises before 1.0). This project pins
> compiler `0.0.30` in `workspace.blood`; syntax may need nudges after Blood upgrades.
> Run `blood rewrite --to X.Y.Z` (see `blood guide upgrading`) when that happens.

## Quick start

Install Blood (Linux/macOS), then clone and test:

```sh
curl -fsSL https://blood-lang.org/install.sh | sh
export PATH="$HOME/.blood/bin:$PATH"

git clone https://github.com/Dev-zwoz/Blood-Engine && cd Blood-Engine
blood test engine            # pure-core unit tests (no window, no GPU)
blood run headless.main      # console demo: scripted input + bouncing balls
```

For the playable window demo you also need Blood's `ui` system libraries
(Vulkan/`wgpu-native`, Wayland or XCB, HarfBuzz/FreeType/Fontconfig on Linux;
Xcode Command Line Tools on macOS). Upstream lists the exact packages in the
[Blood README](https://github.com/anomalyco/blood#native-apps). Then:

```sh
blood pkg lock               # fetch the pinned `ui` packages on first run
blood run native.main        # arrows/WASD move · Space pause · R reset · Esc quit
```

Want to just look at the game first? Open [`preview/index.html`](preview/index.html) —
a browser mirror of the native demo (the engine itself is the Blood code in `engine/`).

## What's inside

| Path | What it is |
| --- | --- |
| [`engine/`](engine/) | The engine core as a pure-Blood library package (`caps: []`, no FFI). `blood test engine` runs anywhere Blood runs. |
| [`examples/headless/`](examples/headless/) | Console demo of the full loop: scripted input → fixed steps → physics → printed positions. Deterministic. |
| [`examples/native/`](examples/native/) | Playable demo: the same world drawn with Blood's GPU `ui.canvas`, real window + keyboard. |
| [`preview/`](preview/) | Browser mirror of the native demo for instant try-outs / GitHub Pages. |
| `workspace.blood` | Members + compiler pin (`0.0.30`). |

### Engine modules (`namespace engine.*`)

- **`engine.math`** — `Vec2` (add/sub/scale/dot/len/normalized/rotate…), `Rect`
  (edges, contains, intersects), sRGB `Color` (+ `rgb8`, named constants), `clamp_f32`/`lerp_f32`.
- **`engine.input`** — keyboard + pointer state owned by the engine: held keys,
  `was_pressed`/`was_released` edges, `axis()` for movement, `Char` keys. Backends feed it events.
- **`engine.world`** — entities are plain `u64` ids (0 = invalid). Components: `Transform`,
  `Velocity`, `Shape` (rect/circle), `Health`. Systems: `step_motion`, `bounce_in_bounds`,
  `keep_in_bounds`, AABB `overlaps`, `damage`. No garbage collector, no allocation in the hot paths beyond iteration lists.
- **`engine.clock`** — fixed-timestep accumulator: bank real frame time, get whole steps back
  (frame time clamped to 250 ms so hitches can't spiral). Deterministic physics at any refresh rate.
- **`engine.render`** — a camera (`world_to_screen`/`screen_to_world`) and a *recording*
  renderer: `submit_world` turns entities into plain `DrawCmd` values. The core never
  touches a GPU, so tests assert exact screen-space output; any backend (native `ui.canvas`,
  terminal, Web) just plays the list back.
- **`engine`** — an `Engine` facade bundling world+input+clock+renderer with a `frame(dt)` step.

## Writing a game

The whole loop, headless or windowed:

```blood
let e = engine.Engine.new(320.0, 240.0)
let hero = e.world.spawn(
    engine.world.Transform.at(engine.math.Vec2 { x: 160.0, y: 120.0 }),
    engine.world.Velocity.constant(engine.math.Vec2.zero()),
    .Some(engine.world.Shape.rect(24.0, 24.0, engine.math.GREEN)),
)

// every frame, after your backend collected events into e.input:
let steps = e.frame(dt)                                   // fixed-step motion
for _ in 0..steps {
    engine.world.bounce_in_bounds(mut e.world, bounds)    // your systems go here
}
e.input.end_frame()                                       // clear key edges

// render (records commands; your backend draws them):
e.renderer.begin(engine.math.BLACK)
engine.render.submit_world(mut e.renderer, e.world)
for i in 0..e.renderer.len() { match e.renderer.at(i) { ... } }
```

Game-specific systems are just functions over `World` — see `Sim.step` in
[`examples/headless/main.blood`](examples/headless/main.blood) for scripted input, and
[`examples/native/main.blood`](examples/native/main.blood) for keyboard steering,
pause/reset, and painting the world with `ui.canvas`.

## Design decisions (v0.1)

- **Pure core, thin backends.** Everything testable lives in `engine/` with zero host
  access. Windowing/GPU lives only in examples today; that's the seam where terminal
  and Web backends attach later without touching game logic.
- **Fixed timestep everywhere.** `engine.clock` + integer-exact test values (the demos
  use `dt = 1/16`) keep simulations reproducible — handy for tests, replays, lockstep netcode.
- **Recording renderer.** `DrawCmd` is data, so rendering is unit-testable and backend-agnostic.
- **Honest simple physics.** AABB collision (circles use their bounding square), wall bounce
  by clamping (overshoot is discarded, not reflected), entity slots retired rather than recycled.
  Each simplification is documented at its definition and listed below as roadmap work.

## Roadmap

- [ ] Sprites/images and text rendering in the native backend (`ui` image slots)
- [ ] Audio hookup via Blood's pure-Blood `audio` package (WAV decode/mix)
- [ ] Terminal backend (`pkg/tui`) so games run over SSH
- [ ] WebAssembly build (`ui.web`) — same core, browser backend
- [ ] Entity slot recycling + archetype ECS when profiles say so
- [ ] Exact circle collision (distance test) alongside AABB
- [ ] Scene/level format (JSON via `@derive(std.Json)`) + a tiny tilemap example
- [ ] 3D: `Vec3`/quaternion camera module, then a `gpu`-backed viewport demo

## Development

```sh
blood test engine                 # engine unit tests (fast, headless)
blood test headless               # deterministic end-to-end sim test
blood check                       # type-check the whole workspace
blood lint                        # style pass
blood run headless.main           # console demo
blood run native.main             # window demo (needs `ui` system libs)
```

New engine code belongs in `engine/` as `engine.<module>` with a sibling
`<module>_tests.blood`. Keep the core pure: no `std.sys.*` host calls, no `ui`
references — push platform needs into backends/examples.

## License

MIT — see [LICENSE](LICENSE). Blood itself is MIT-licensed by Anomaly.
