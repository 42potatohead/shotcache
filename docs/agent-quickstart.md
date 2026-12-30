# ShotCache for AI coding agents

ShotCache 0.3.0 gives code-writing agents a verified local cache and an explicit
dependency graph for iterative media work. No MCP server is required for agents
that can execute a CLI. Use it when the project has expensive independent
artifacts, not to replace every single-purpose command.

## Install the optional Agent Skill

The portable [ShotCache skill](../skills/shotcache/SKILL.md) follows the
[Agent Skills specification](https://agentskills.io/specification).
Once installed, supported agents can decide whether to load it based on the
task; it does not install ShotCache or grant tool permissions automatically.

Discover the skill with `npx skills add 42potatohead/shotcache --list`. If you choose to install it, use `npx skills add 42potatohead/shotcache --skill shotcache` after reviewing its source.

Clone the repository, review the skill and copy its directory into your
agent's skills folder. Use the project-specific folder when sharing it with
a team, or your own user folder for personal reuse.

| Agent | Project folder | Personal folder |
| --- | --- | --- |
| [Codex](https://developers.openai.com/api/reference/cli) | `.agents/skills/shotcache/` | `~/.agents/skills/shotcache/` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/shotcache/` | `~/.claude/skills/shotcache/` |

Example, from your creative project directory with a separate local clone:

```sh
mkdir -p .agents/skills
cp -R /path/to/shotcache/skills/shotcache .agents/skills/
```

On Windows use `Copy-Item -Recurse` in PowerShell. Restart/reload the agent
if its skill list has not refreshed. Explicitly request "Use ShotCache to
cache my independent shots and rebuild only modified outputs" to try it.
Use the equivalent `.claude/skills` location for Claude Code. Review the
skill content before installing; it contains no executable scripts.

## Install the CLI and prove the workflow

Requires Python 3.11+; install FFmpeg and FFprobe for the media demo.
In an activated project environment:

```sh
python -m pip install shotcache==0.3.0
shotcache --version
shotcache demo agent-demo --json
shotcache plan -f agent-demo/shotcache.json --json
shotcache report -f agent-demo/shotcache.json --json
```

Alternatively, install via npm with `npm install -g shotcache@0.3.0` or run
`npx shotcache@0.3.0 --help` (Node 18+ and Python 3.11+ required).
The launcher uses the same verified Python wheel with no npm dependencies.

Pick a new demo directory. Actual synthetic CPU FFmpeg run: cold 11 built,
warm 11 hits, single-shot edit 2 built and 9 hits. This is proof of selective
rebuild, not a diffusion-model performance benchmark. The exact 0.3.0 wheel
also passed a model-free CUDA ComfyUI recovery and importer smoke test.

## Adapt a code-driven animation pipeline

Use the [video-as-code starter](../examples/code-animation/README.md) to see how ordinary Python rendering commands, scene settings and FFmpeg composition fit together. On the exact installed 0.3.0 package, the local starter built three shots plus assembly, then reused all four stages; editing one shot rebuilt only that shot and assembly. It needs no AI model or GPU. Replace its renderer with your existing script and declare all material inputs. Follow the [target-only adoption guide](adopting-existing-pipeline.md) to preview an individual shot before rebuilding assembly.

## Inspect and import an existing ComfyUI API export

Use the user's trusted, API-format workflow JSON. Read the actual field IDs
and types. The following example assumes the graph has a text string at
`6:text` and an integer seed at `3:seed`; replace these with inspected IDs.

```sh
shotcache comfy-inspect workflow.json --json
shotcache comfy-import workflow.json film-project --runtime local-model-pin-v1 --shots 3 --text 6:text --seed 3:seed
shotcache plan -f film-project/shotcache.json --json
```

The runtime pin should describe the actual ComfyUI server, model,
custom-node and asset revisions. Import does not contact the server or
download models. When the user explicitly approves trusted local rendering,
run:

```sh
shotcache run -f film-project/shotcache.json --allow-comfyui --json
shotcache report -f film-project/shotcache.json --json
shotcache dashboard -f film-project/shotcache.json
```

The dashboard is read-only and binds to loopback with a random access token.
Do not expose it over the network. A manifest is not authorization to run an
arbitrary program, call a paid provider, or retry ambiguous jobs.

Use `shotcache run --help` for resource limits and opt-ins, and
`shotcache pending --help` for recovery. For precise semantics and supported
adapters, see [architecture](architecture.md), [production integrations](production-integrations.md)
and [external adapter contract](adapters.md).
