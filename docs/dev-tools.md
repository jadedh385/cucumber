# Developer tools

Claude Code plugins and tools used to build Cucumber. None are needed to run
or test the app (see the README for that); they are the working set for
anyone developing with Claude Code.

## Claude Code plugins

Add each marketplace once (`/plugin marketplace add <repo>`), then
`/plugin install <plugin>@<marketplace>`.

| Plugin | Marketplace repo | What it gives us |
|---|---|---|
| `ecc@ecc` | `https://github.com/affaan-m/ECC.git` | Review, TDD, build-fix and PR commands; the Django, Python and security reviewers and skills; the coding-style, testing and git rules |
| `claude-mem@thedotmack` | `thedotmack/claude-mem` | Memory across sessions: recent-work context at session start and searchable past observations |
| `savvy-flow@claude-kit` | `johnnyvizz/claude-kit` | Splits a large task across worker agents |
| `savvy-progress@claude-kit` | `johnnyvizz/claude-kit` | Progress bar for those workers |
| `prompt-refiner@jade-mods` | `jadedh385/claude-mods` | Jade's own prompt-tidying mod |

## Command-line tools

| Tool | Use |
|---|---|
| `graphify` | Builds a graph of the code: `graphify update .` writes `graphify-out/` (git-ignored). Query it with `graphify explain "<node>"` or `graphify path "A" "B"`. |
