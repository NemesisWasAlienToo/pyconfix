import argparse
import curses
import os
import sys
from ._version import __version__ as VERSION
from .core import UnknownOptionError
from .option import ConfigOptionType
from .runner import pyconfix

# Mistakes in the schema, the saved files or the command line, and a terminal
# the menu can't use. They print as one line; any other error is a bug and
# keeps its traceback.
USER_ERRORS = (ValueError, UnknownOptionError, OSError, curses.error)

def run_action(config, name, show_value, show_trace, jobs=1):
    """Run the action ``name`` and return whether it succeeded."""
    option = config.get_option(name)
    if option is None or option.option_type != ConfigOptionType.ACTION:
        print(f"'{name}' is not a task", file=sys.stderr)
        return False
    session = config.create_evaluation_session(jobs=jobs)
    try:
        value = session.get(name)()
    except KeyboardInterrupt:
        # The session has already stopped the running tasks.
        print(f"Task '{name}' cancelled", file=sys.stderr)
        sys.exit(130)
    trace = session.trace
    if show_value:
        print(f"Value: {value}")
    if show_trace:
        print(f"Trace: {trace}")
    # A disabled action never starts, so its trace is empty.
    if not trace:
        print(f"Task '{name}' is disabled", file=sys.stderr)
        return False
    if value is False:
        causes = [cause for cause in session.failed_tasks() if cause != option.name]
        reason = " due to " + ", ".join(f"'{cause}'" for cause in causes) if causes else ""
        print(f"Task '{name}' failed{reason}", file=sys.stderr)
        return False
    return True

def print_option(config, name):
    """Print the value of the option ``name`` and return whether it exists."""
    option = config.get_option(name)
    if option is None:
        print(f"'{name}' is not an option", file=sys.stderr)
        return False
    # Tasks and groups have no value to print.
    if option.option_type in (ConfigOptionType.ACTION, ConfigOptionType.GROUP):
        print(f"{name}: {option.option_type}")
    else:
        print(f"{name}: {config.get(name)}")
    return True

def parse_args():
    parser = argparse.ArgumentParser(description="Pyconfix configuration runner")
    parser.add_argument(
        "schema_files",
        metavar="FILE",
        nargs="*",
        help="Schema file(s). Can provide multiple files; defaults to pyconfixfile.json, then pyconfixfile.yaml"
    )
    parser.add_argument(
        "-l", "--load",
        metavar="FILE",
        action="append",
        help="Load configuration files"
    )
    parser.add_argument(
        "-p", "--print",
        metavar="OPTION",
        help="Prints the value of an option"
    )
    parser.add_argument(
        "-r", "--run",
        metavar="ACTION",
        action="append",
        help="Runs an action"
    )
    parser.add_argument(
        "--progress",
        choices=["plain", "list"],
        default="plain",
        help="How the menu shows running tasks: their output, or a list of them (default plain)"
    )
    parser.add_argument(
        "-j", "--jobs",
        metavar="N",
        type=int,
        default=1,
        help="Run at most N tasks at once, default 1"
    )
    parser.add_argument(
        "-v", "--value",
        action="store_true",
        help="Print the action's return value (used with --run)"
    )
    parser.add_argument(
        "-t", "--trace",
        action="store_true",
        help="Print the action execution trace (used with --run)"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save the settings, with any -l and -o applied, without opening the menu"
    )
    parser.add_argument(
        "-c", "--cache",
        metavar="FILE",
        default="pyconfix_output_config.json",
        help="File the settings are loaded from and saved to (default pyconfix_output_config.json)"
    )
    parser.add_argument(
        "--dump",
        action="store_true",
        help="Dumps the current configuration to output"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"pyconfix {VERSION}",
        help="Show program's version number and exit"
    )
    parser.add_argument(
        "--show-disabled",
        action="store_true",
        help="Show disabled options in the interface"
    )
    parser.add_argument(
        "-o", "--option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Pass key=value pairs. Can be used multiple times."
    )
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.run and len(args.run) > 1:
        parser.error("--run can only be used once")
    args.run = args.run[0] if args.run else None
    options_dict = {}
    for item in args.option:
        if "=" not in item:
            parser.error(f"Invalid format for option '{item}'. Expected KEY=VALUE.")
        key, value = item.split("=", 1)
        options_dict[key] = value
    args.option = options_dict
    return args

def main():
    args = parse_args()
    code = 0
    try:
        code = run(args)
        sys.stdout.flush()
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except BaseExceptionGroup as group:
        # Both sides of a parallel operator failed.
        errors, others = group.split(USER_ERRORS)
        if others:
            raise
        _exit_with(_leaves(errors))
    except USER_ERRORS as error:
        _exit_with([error])
    except KeyboardInterrupt:
        # Ctrl+C in the menu, or while loading.
        sys.exit(130)
    if code:
        sys.exit(code)

def _leaves(error):
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]

def _exit_with(errors):
    for error in errors:
        print(error, file=sys.stderr)
    sys.exit(1)

def run(args):
    if args.print and args.dump:
        print("Incompatible flag combination: --print, --dump")
        return 1

    output_file = args.cache

    # 1. Build the config and load the schema explicitly.
    config = pyconfix()
    config.load_schema(schema_files=args.schema_files or None)
    for key in args.option:
        option = config.get_option(key)
        if option is None:
            print(f"'{key}' is not an option", file=sys.stderr)
            return 1
        if option.option_type in (ConfigOptionType.ACTION, ConfigOptionType.GROUP):
            print(f"'{key}' has no value to set", file=sys.stderr)
            return 1
        value = args.option[key]
        if option.option_type == ConfigOptionType.BOOL and value.lower() in ["true", "false"]:
            args.option[key] = value.lower() == "true"
        elif option.option_type == ConfigOptionType.INT and value.removeprefix('-').isdigit():
            args.option[key] = int(value)

    # 2. Apply saved selections: the cached output file (if present), then any
    #    -l files and -o key=value overrides.
    if os.path.exists(output_file):
        config.apply_config(config_files=[output_file])
    config.apply_config(config_files=args.load or [], overlay=args.option)

    # 3. Either run the interactive TUI or answer the headless query.
    if args.save or args.print or args.dump or args.run:
        succeeded = not args.run or run_action(config, args.run, args.value, args.trace, args.jobs)
        if args.print:
            succeeded = print_option(config, args.print) and succeeded
        elif args.dump:
            print(config.dump())
        elif not args.run:
            # Pure CLI mode (no query/run): persist the applied configuration.
            config.save(output_file)
        if not succeeded:
            return 1
    else:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("TUI Mode needs a terminal", file=sys.stderr)
            return 1
        config.run(output_file=output_file, show_disabled=args.show_disabled,
                   progress=args.progress, jobs=args.jobs)
    return 0

if __name__ == "__main__":
    main()
