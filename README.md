# Baro-Mod-Tools

One game-update check for a set of Barotrauma mods (the Co0pDawg mods). After a game or DLC update it checks every mod against the installed game. A mod's declared `gameversion` is bumped only after a clean run.

## Run it

```
python -I -B update_check.py --precheck          # exit 0 when the game, a DLC or LuaCs changed since the last full run
python -I -B update_check.py                     # check every mod (same as --full)
python -I -B update_check.py --mods Hold-Fire    # check some mods (comma-separated)
python -I -B update_check.py --bump Hold-Fire --worktree <checkout on a branch>
python -I -B tests/test_update_check.py          # the tool's own tests
```

Settings come from the environment or from `local.json` (gitignored):

| Setting | Environment | `local.json` |
|---|---|---|
| Game folder | `BAROTRAUMA_DIR` | `game` |
| Folder holding the mod repos | `BARO_PROJECTS_DIR` | `projects` |
| A [Baro-Modding-Kit](https://github.com/Co0pDawg/Baro-Modding-Kit) checkout (its mod audit) | `BARO_MODDING_KIT` | `kit` |
| Lua interpreter (default: the newest Lua 5.2 or later on PATH) | `BARO_LUA` | `lua` |

Reports go to `.state/summary.md` and `.state/<mod>/report.md` (gitignored). Paths in them are redacted.

## What it checks

For each mod (`mods/<name>.json`), `--full`:

1. Makes a temporary shared clone of the mod repo (`git clone --shared`) and checks out `ref` (default `origin/main`). The mod repo itself is never written to. The tool doesn't fetch, so fetch the repos first if you want their latest `origin/main`.
2. Runs the mod's `build` step when its packages are generated (the build stamps the installed game version).
3. For each package:
   - the filelist and every `.xml` parse;
   - the Baro-Modding-Kit audit runs: load errors, unresolved references, broken asset paths, duplicates, override drift from the current game, unknown elements and attributes, missing variant targets;
   - the declared `gameversion` is compared with the installed game.
4. Checks the Lua syntax of every `.lua` file.
5. Runs the mod's own tests (`tests` in its config).
6. Compares the audit counts with the mod's last good run.

Verdicts work like EK Utility's `game_update_check.py`:

| Verdict | Meaning | Exit code |
|---|---|---|
| OK | Everything passed. | 0 |
| OK (with skips) | Everything that ran passed, but a check was skipped. | 0 |
| REGRESSIONS | An audit count went up since the last good run. | 2 |
| FAILED | A check failed or could not run. | 1 |

A stale `gameversion` is a NOTE. The first run of a mod sets its audit baseline, so count regressions show from the second run on.

## The bump rule

`--bump MOD --worktree DIR` bumps only when all of these hold:

1. The installed game is newer than a package's declared `gameversion`.
2. A check of DIR ends with a plain **OK**. REGRESSIONS, FAILED and skips all block the bump.
3. The edit touches only the `gameversion` value of the package filelists. `modversion` and every other byte stay.

After the edit it checks again, and puts the filelists back if that rerun isn't OK (exit 4). It never commits, pushes, merges or publishes. The person running it commits on a branch and opens a draft PR with `.state/<mod>/report.md` as the body.

Mods whose packages are generated (`build`, or `generated_in_repo`) aren't bumped: rebuilding them stamps the version (exit 5).

## Mod config

```json
{
  "name": "Hold-Fire",
  "repo": "Hold-Fire",
  "ref": "origin/main",
  "packages": ["HoldFire"],
  "tests": [{"name": "lua tests/run_tests.lua", "cmd": ["{lua}", "tests/run_tests.lua"]}]
}
```

- `packages`: the package folders, each holding a `filelist.xml`. With `build` they're folders under `{out}`.
- `build`: one command, or a list of commands, that writes the packages under `{out}`.
- `tests[].cmd`: placeholders are `{python}`, `{lua}`, `{game}` and `{out}`. Tests run from the checkout root, with `BAROTRAUMA_DIR` set.
- `tests[].needs_current_gameversion`: the test requires `gameversion` to equal the installed game. While a package is stale the test runs on a temporary copy with the bump applied, so its other failures still count.
- `git_branches`: extra branches the mod's own tools read, such as `upstream`.
- `generated_in_repo`: the committed package is a build output; the value is the rebuild command.

## Not covered

Nothing here runs the game. Loading, rendering, Lua against the real game API (the tests use stubs), multiplayer and campaign behaviour still need a play test.
