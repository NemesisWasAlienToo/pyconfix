# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]
### Added
- Empty

### Changed
- Empty

### Fixed
- A failed task cut short by `| head` exited with 120 and printed `BrokenPipeError`

### Deprecated
- Empty

### Removed
- Empty

### Security
- Empty

---

## [2.3.2]
### Changed
- Menu rows show the option's type on the right, after the value
- Groups and tasks show no value

---

## [2.3.1]
### Changed
- `--cli` is now `--save`
- `--run` can only be used once
- `-o` reads the value by the option's type
- Without a terminal, the menu exits with 1 and a one-line message

### Fixed
- `-c FILE` sets the settings file. It took no value before
- `-o` on a string option rejected `false` and numbers
- Output cut short by `| head` printed `BrokenPipeError`

---

## [2.3.0]
### Changed
- `-o` with an unknown option, a task or a group exits with 1
- `-p` prints `action` or `group` for tasks and groups, and exits with 1 for an unknown option
- CLI errors print as one line
- An unknown name in `needs` or `deps` names the option that uses it
- Invalid YAML and JSON errors give the line and column
- A failed `--run` names the tasks that made it fail
- Task output lines start with the task's name with one job too
- In the menu, a task's output stays on screen until you press Enter
- Ctrl+C in the menu cancels the running task, or quits with 130

### Fixed
- Ctrl+C in the menu printed a traceback
- Ctrl+C in the task list left scripts running

---

## [2.2.0]
### Added
- @&& and @|| run both sides at once
- ;&& and ;|| run both sides in order
- pyconfix -j N runs at most N tasks at once, in --run and the menu
- With -j above 1, task output lines start with the task's name
- pyconfix --progress=list shows running tasks as a list in the menu
- p in the menu switches between output and list
- q in the list, or Ctrl+C with --run, cancels running tasks
- pyconfix --run exits with 130 when cancelled
- create_evaluation_session(jobs=1)
- parallel example

### Changed
- Sessions are thread-safe
- Tasks run on worker threads
- A task that raises is not run again in the same session
- Scripts can't open the terminal, so password prompts fail
- New menu look: title bar, key hints, value column
- Saving shows a message instead of a screen

---

## [2.1.0]
### Added
- config.include also imports aliases
- Examples folder with one example per feature

### Changed
- example.py moved to examples/everything
- The minimal examples moved to examples/minimal

---

## [2.0.0]
### Breaking changes
- load_schem is now load_schema, and schem_files is now schema_files
- An action with failed needs returns False instead of None
- pyconfix --run exits with 1 if the task fails, is disabled or doesn't exist
- Enums hold the choice name instead of the index
- Setting a value or default of the wrong type raises an error
- Saved config files with wrong types raise an error
- Dependency functions receive the session instead of the core
- Enum choices are case sensitive in expressions
- Enum choices must be strings
- aliases is a reserved schema key
- The parser takes the getter in evaluate_postfix
- load_schema and parse_options moved to pyconfix.schema
- Dependency cycles raise ValueError

### Added
- YAML schemas with pip install pyconfix[yaml]
- JSON and YAML files can include each other
- find_schema looks for JSON first, then YAML
- load_schema([]) loads nothing
- Actions can run shell scripts
- Externals can run a shell script at load
- Action aliases
- Extra alias fields are passed to the action as arguments
- Aliases section in schemas
- Needs in schemas
- Needs can call actions
- String dependencies and needs work from Python
- do_not_cache option
- Evaluation sessions
- get_option returns the option itself
- Enum choices can be read as attributes
- Negative values in expressions
- New file formats are a single file in pyconfix/formats

### Changed
- Schema loading moved to schema.py
- Options know their parent
- Results are cached per session
- TUI reuses the session until a value changes
- Aliases can't use a built-in type name

### Fixed
- && and || skip the right side when possible
- Doing math with None results in None
- Group dependencies and needs apply to all children
- Better cycle detection
- Malformed expressions fail before anything runs
- Unterminated strings raise an error
- Bad schema top entries raise an error
- Negative numbers work with -o
- Saved configs no longer override external options

### Removed
- register_format, ConfigFormat and JsonFormat

---

## [1.2.0]
### Added
- `pyconfix.include(other, parent=None)` — the Python-side counterpart to the JSON `include` directive. Merges another config's options (nested children and actions included) into this one through the normal add path, so names stay globally unique. Pass a group as `parent` to nest the imported options under it. This lets options and actions be distributed across files and composed, while each module's config stays runnable standalone.
- `python -m pyconfix` gained `--run ACTION` (`-r`) to execute an action headlessly, plus `--value` (`-v`) and `--trace` (`-t`) flags.
- `ConfigOption` deduces its type from the value when `option_type` is omitted, mirroring the JSON short forms: bool/int/string from the default, `enum` from `choices`, `action` from a callable default, `group` from an `options` list. So a simple option is just a name and a value.

### Changed
- `ConfigOption`'s second positional argument is now `default` (was `option_type`); `option_type` is now optional. Every shipped call site uses keyword arguments, so the library and examples are unaffected — but code that passed `option_type` positionally must switch to the keyword.
- Running an action from the CLI is now quiet by default — neither the return value nor the execution trace prints. Pass `--value` (`-v`) and/or `--trace` (`-t`) to show them. Applies to both `example.py` and `python -m pyconfix`.
- Cleaned up the syntax for alias some more. Now the name is the second argument.

---

## [1.1.0]
### Changed
- Renamed the action/group gate from `requires` to `needs` — the Python parameter (`ConfigOption(..., needs=...)`, `@config.action_option(needs=...)`) and the schema-reserved key. Behaviour is unchanged (a callable evaluated before the action runs); the JSON "not supported in the schema" error now names `needs`.

---

## [1.0.0]
First stable release. The public Python API and the JSON schema syntax are now considered stable.

### Changed
- Default output file is now `pyconfix_output_config.json`.
- Schema field names — and their short aliases and `include` — are reserved: using one as an option **name** now raises a clear error instead of being silently misparsed. Matching is exact/lowercase, so `TYPE` or `DATA` are still valid names.
- Version is now sourced from a single `pyconfix.__version__`, so the CLI (`pyconfix --version`) and the package metadata can no longer drift.

### Fixed
- `requires` in a JSON schema now raises a clear "not supported in the JSON schema; define it via the Python API" error instead of a confusing option-construction failure. (Schema support may return in a later release.)

### Removed
- Dropped a stale, broken `test.py` script from the repository root.

---

## [0.21.0]
### Added
- Short field aliases in the JSON schema: `deps` (`dependencies`), `desc` (`description`), `def` (`default`), and `opts` (`options`). Setting both a field and its alias on the same option raises an error; the short forms are reserved keys like the canonical names.

---

## [0.20.0]
### Added
- Explicit, chainable `load_schem()` and `apply_config()` steps on the runner (each returns the instance), so API users control when and in what order the schema is loaded and saved selections are applied.
- Sensible defaults for the schema file (`pyconfixfile.json`) and config file (`output_config.json`) so the minimal example is a one-liner.
- Decorator API (`action_option` / `group_option`) now lives on the runner.
- `pyconfix.save(output_file, output_diff=False, save_func=None)` — one method that writes the config (full dump, or diff when `output_diff=True`) and runs the optional save hook, returning the written data. The TUI, `example.py`, and `python -m pyconfix` all persist through it.

### Changed
- Loading and applying no longer happen implicitly inside `run()`; call `load_schem()` / `apply_config()` explicitly first.
- `run()` now only launches the interactive TUI and takes the TUI-only settings `output_file`, `show_disabled`, and `save_func`.
- `save_func` now receives a single argument — the flattened config dict: `save_func(config_data)`.
- `serializer.write_config(output_file, config_data, save_func=None)` new signature.
- Flattening for display (`_flatten_options`) moved from Core to the TUI.
- Config-file merging and `overlay` handling moved from `Core.apply_config` to the runner's `apply_config`.
- `apply_config()` with no arguments now applies nothing (schema defaults are kept) instead of loading a default file; a named config file must exist or a `ValueError` is raised. The shipped `example.py` and `python -m pyconfix` check `os.path.exists` before loading the saved `output_config.json`, so a fresh checkout works and the TUI's save creates the file for later runs.

### Fixed
- Fixed a crash on entering TUI search mode (it referenced a helper that had moved to the TUI).
- Updated `python -m pyconfix` to the new load/apply/run API.
- In-session action attribute lookups report unknown keys before checking availability, giving a clear error instead of a `NoneType` failure.
- `include` directives nested inside a group's options are now resolved (they were silently dropped); an included file's name no longer overrides the outer file's config name.
- A schema enum with an out-of-range `default` now coerces to the first choice instead of crashing the load, matching the Python `ConfigOption` behaviour.
- Dependency name resolution reuses `core._get` (one resolver shared with attribute access) instead of a second hand-rolled tree walk, and `diff()` no longer recomputes availability that `dump()` already determined.
- `add_options` now raises `ValueError` on a duplicate option name, tracked in a persistent set on the manager so names stay globally unique across calls (including nested group children). A repeated `load_schem()` therefore fails loudly instead of silently duplicating the option tree. (Surfaced and fixed a real duplicate `SUB_B`/`SUB_C` in the example `schem.json`.) The decorator API (`action_option` / `group_option`, including grouped actions) reserves names through the same guarantee, so every path that adds an option is guarded against duplicates.
- The library no longer calls `sys.exit()`/`exit()` on bad input: loading a missing schema file, a schema with more than one top-level entry, or a corrupt saved-config JSON now raises `ValueError` so an embedding application can catch it instead of having its process terminated.
- Applying a saved config whose enum value is not a valid choice now raises a clear, named `ValueError` (naming the option and its valid choices) instead of a bare `ValueError: '...' is not in list`. A blank/empty value still restores the option's default.

### Removed
- Constructor no longer accepts `schem_files`, `output_file`, or `expanded`; `run()` no longer accepts `graphical`, `config_files`, or `overlay`.

---

## [0.12.1]
### Added
- Added missing power operator
- New syntax for simplicity

### Changed
- Syntax of the json file

### Fixed
- Power operator
- Operator order
- Fixed search for groups

### Deprecated
- Old json syntax

---

## [0.10.6]
### Added
- Added support for multiple config files
- Added get function for Group Proxy
- Added default title for unnamed config
- Added default value for multiple choice options
- Added aliase support
- Added a main script file
- Added flag for specifying config files to the command script
- Added version flag to the command script

### Changed
- Unified the diff and output path
- Unified the save function by adding a diff flag and using the same function for both paths
- Improved the way arguments are passed to the object in the default command script
- Removed `graphical` from internal variables
- Unified the function for loading config files and the cache file
- Changed minimal python version for this package
- Cleaned up the folder structure

### Fixed
- Added error handling for loading of config files
- Fixed missing module
- Windows command

---

## [0.8.0]
### Added
- Stack trace for action execution
- Added capability to create groups and actions in it using decorators
- Added create_config fucntoin architecure example in the example for integration with other tools like conan, CMake, etc

### Changed
- Changed the name of the multiple option type to enum
- Change the option type implementation from string to StrEnum for safety

### Fixed
- Fixed the checked stack for the case the action is disabled

### Deprecated
- multiple_option type

### Removed
- --no-file-write flag in example.py removed since it was superficial and could be reproduced with other functions

---

## [0.7.0] - 2025-06-14
### Added
- action_option decorator added for easy function addition

### Removed
- Write to function option removed due to it being reproducible now using the API functions

### Changed
- Example improved

---