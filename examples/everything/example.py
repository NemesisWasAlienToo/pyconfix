import time, argparse, sys, os, shutil
from pyconfix import pyconfix, ConfigOption, ConfigOptionType, find_schema, shell_action
from database_module import create_database_module
import platform

### This function saves the current configurations in a defconfig-like format.
### Custom save functions can be used to export the settings in any format.
def custom_save(json_data):
    with open("output_defconfig", 'w') as f:
        for key, value in json_data.items():
            if value is None or (isinstance(value, bool) and value == False):
                f.write(f"# {key} is not set\n")
            elif isinstance(value, str):
                f.write(f"{key}=\"{value}\"\n")
            else:
                f.write(f"{key}={value if value != True else 'y'}\n")

### This function creates the config object making it accessible for use
### by external tools like conan and CMake.
def create_config():
    config = pyconfix()

    ### Aliases can be registered with a dedicated helper
    config.register_alias(
        name='tri-state',
        option_type=ConfigOptionType.ENUM,
        choices=["INTEGRATED", "MODULE", "DISABLED"]
    )

    ### Action aliases are reusable actions. Any extra keyword on an option using one
    ### is an argument, which a shell script reads as an environment variable.
    config.register_alias(
        name='debian-container',
        option_type=ConfigOptionType.ACTION,
        default=shell_action('docker run --rm -e script debian:stable-slim sh -c "$script"')
    )

    ### Config options can be added using helpers or plain ConfigOption objects
    config.add_options(
        config.option_from_alias('tri-state', name='NEW_MODULE_TRI_STATE_FROM_PYTHON'),
        config.option_from_alias('string', name='STRING_FROM_ALIAS', default='Default string value'),
        ConfigOption(
            name='HAS_DOCKER',
            option_type=ConfigOptionType.EXTERNAL,
            default=shutil.which('docker') is not None
        ),
        config.option_from_alias(
            'debian-container',
            name='PYTHON_DEBIAN',
            dependencies=lambda x: x.HAS_DOCKER,
            script='echo "Hello from $(head -1 /etc/os-release)"; sleep 2'
        ),
        ### The type is deduced from the value, so name + default is enough.
        ConfigOption('MAX_THREADS', 4),
        ConfigOption(
            name='OS',
            option_type=ConfigOptionType.EXTERNAL,
            default=platform.system()
        ),
        ConfigOption(
            name='PYTHON_EVALUATED',
            option_type=ConfigOptionType.EXTERNAL,
            default=".".join(map(str, sys.version_info[:3]))
        ),
    )

    ### Actions can also be added using a decorator for ease
    @config.action_option(
        needs=lambda x: x.LOG_LEVEL, 
        dependencies=lambda x: x.ENABLE_FEATURE_A and x.NEW_MODULE_TRI_STATE_FROM_PYTHON == x.DISABLED,
    )
    def build(x):
        print("Building...")
        time.sleep(2)
        return True
    
    # First define a group
    deployment_group_proxy = config.group_option("deployment", dependencies=lambda x: x.ENABLE_FEATURE_A)

    # Sub options can be added to the group with its add_options() method, which
    # registers their names the same way as every other add path.
    deployment_group_proxy.add_options(
        ConfigOption(
            name='SUB_OPTION',
            option_type=ConfigOptionType.BOOL,
            default=False
        )
    )

    # Then use the group's action_option decorator to add actions easier
    @deployment_group_proxy.action_option(
        needs=lambda x: x.build(),
        dependencies=lambda x: x.ENABLE_FEATURE_A
    )
    def deploy(x):
        print("Deploying...")
        time.sleep(2)
        return True
    
    @config.action_option(
        needs=lambda x: x.deploy(),
    )
    def test(x):
        print("Testing...")
        time.sleep(2)
        return True

    ### Options and actions can be split across files/modules and pulled together
    ### with include(). Here the database module (imported from database_module.py)
    ### is nested under its own group.
    database_group = config.group_option("database").get()
    config.include(create_database_module(), parent=database_group)

    config.load_schema(schema_files=[find_schema("schem")])
    return config

def parse_args():
    parser = argparse.ArgumentParser(description="Pyconfix configuration runner")
    parser.add_argument(
        "-l", "--load",
        metavar="FILE",
        action="append",
        default=[],
        help="Load configuration files"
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
        "-p", "--print",
        metavar="OPTION",
        help="Prints the value of an option"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save the settings, with any -l and -o applied, without opening the menu"
    )
    parser.add_argument(
        "--expanded",
        action="store_true",
        help="Default state of groups"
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

    for key, value in options_dict.items():
        if value.lower() in ["true", "false"]:
            options_dict[key] = value.lower() == "true"
        elif value.removeprefix('-').isdigit():
            options_dict[key] = int(value)
        else:
            options_dict[key] = value
    args.option = options_dict
    return args

def main():
    #################################################
    # Parse arguments ###############################
    #################################################
    args = parse_args()

    #################################################
    # Create pyconfix instance ######################
    #################################################
    config = create_config()

    #################################################
    # Apply configs #################################
    #################################################
    default_output_file = "pyconfix_output_config.json"
    # Load the previous save only if it exists. On the first run there is none;
    # pressing save in the TUI creates it, and later runs will load it.
    if os.path.exists(default_output_file):
        config.apply_config(config_files=[default_output_file])
    config.apply_config(config_files=args.load, overlay=args.option)
    
    #################################################
    # Run pyconfix ##################################
    #################################################
    if not (args.save or args.run or args.print):
        config.run(output_file=default_output_file, show_disabled=True, save_func=custom_save,
                   progress=args.progress, jobs=args.jobs)
    else:
        ### Option values can be accessed as attributes.
        ### Options can also be retrieved using the get method.
        ### Actions run in a session, which runs at most `jobs` tasks at once.
        succeeded = True
        if args.run:
            session = config.create_evaluation_session(jobs=args.jobs)
            value = session.get(args.run)()
            trace = session.trace
            ### A disabled action has an empty trace, and a failed one returns False.
            succeeded = bool(trace) and value is not False
            if args.value:
                print(f"Value: {value}")
            if args.trace:
                print(f"Trace: {trace}")
        if args.print:
            print(f"{args.print}: {config.get(args.print)}")

        ### Without the menu there is no save key, so --save saves explicitly.
        ### This writes the JSON output file and runs custom_save.
        if args.save:
            config.save(default_output_file, save_func=custom_save)
        if not succeeded:
            sys.exit(1)

if __name__ == "__main__":
    main()
