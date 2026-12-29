# External adapter protocol (development)

Define an `adapter` action to connect independently maintained renderers,
generators, TTS programs and postprocessors without importing their code into
ShotCache. See the [runnable example](../examples/adapter/).

```sh
shotcache run -f examples/adapter/shotcache.json --allow-adapters
```

The action accepts an executable on PATH or an absolute executable, an explicit
runtime/version pin, a JSON config object, an optional declared script input,
and optional timeout. For example:

```json
{"type":"adapter","executable":"python","script":"script","runtime":"renderer-v1","config":{"quality":"high"}}
```

The executable is invoked without a shell in private staging as
`executable [staged-script] request.json`. The UTF-8 request looks like:

```json
{"protocol":1,"config":{"quality":"high"},"inputs":{"source":"/staged/input"},"dependencies":{"shot:frame":"/staged/dependency"},"outputs":{"image":"/staged/output.png"}}
```

Write every declared output path, and exit zero only when complete. Artifacts
are independently verified and committed by ShotCache; a nonzero exit or missing
output fails the build. The executable bytes, explicit runtime pin, config,
script bytes, inputs, dependency contents and output layout participate in the
cache key. A warm hit never launches the executable. External adapters are
expensive by default and require the distinct `--allow-adapters` flag.

This is a trusted executable contract, not a sandbox or plugin registry.
No API keys are copied from the environment by the runner. Do not put secrets
in config. Adapters must arrange their own secure credential handling, pin
their external dependencies, and avoid detached background work. Paid/remote
operations are not automatically recoverable: the adapter must implement its
own idempotency/receipt strategy before being used for such requests.
