# MIT License
#
# Copyright 2025 Nemesis
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

"""Top-level runner for pyconfix.

``pyconfix`` is the object users construct. It is the top of the dependency
graph: it owns a :class:`~pyconfix.core.Core` and calls schema (schema files),
the serializer (config files), core (options) and, when interactive, the TUI
(curses). Nothing lower calls back up here.

All option-related access (``add_options``, ``register_alias``, ``get``,
attribute lookups, actions, ...) is forwarded to the underlying Core, so from a
user's perspective ``pyconfix`` behaves exactly as before while the actual option
logic lives in Core.
"""

from .core import Core
from .option import ConfigOption, ConfigOptionType
from . import schema, serializer


class pyconfix:
    def __init__(self):
        # Bypass __getattr__ during construction.
        object.__setattr__(self, "_core", Core())

    def __getattr__(self, name):
        # Only reached for attributes not found on the runner itself. Everything
        # option-related lives on the Core, so forward there.
        if name == "_core":
            raise AttributeError(name)
        return getattr(self._core, name)

    @property
    def core(self):
        """The underlying option manager."""
        return self._core

    def load_schema(self, schema_files=None):
        """Read and import schema files into the core option tree.

        Without ``schema_files``, loads ``pyconfixfile`` in the first format found.
        """
        if schema_files is None:
            schema_files = [schema.find_schema("pyconfixfile")]
        schema.load_schema(self._core, schema_files)
        return self

    def apply_config(self, config_files=None, overlay=None):
        """Apply saved selections (and an optional overlay) to the options.

        Every named config file must exist (a missing one raises). With no
        argument nothing is loaded and the schema defaults are kept; callers that
        want to load a saved file "only if it's there" should check existence
        first (see example.py).
        """
        saved_config = serializer.read_config_files(config_files or [])
        if overlay: saved_config.update(overlay)
        self._core.apply_config(saved_config)
        return self

    def include(self, other, parent=None):
        """Merge another config's options into this one.

        ``other`` is another ``pyconfix`` (or a bare ``Core``); every one of its
        top-level options — and their nested children and actions — is added
        through the normal add path, so names are registered/indexed and any
        duplicate raises. Pass ``parent`` (a group option, e.g.
        ``cfg.group_option("db").get()``) to nest the included options under it.
        Its aliases are added too, and a name that already exists raises.

        This is the Python-side counterpart to the JSON ``include`` directive:
        how you obtain ``other`` (import a module and call a builder, read a
        variable, ...) is left entirely to the caller.
        """
        source = other.core if hasattr(other, "core") else other
        for name in source.aliases:
            if name in self._core.aliases:
                raise ValueError(f"Alias '{name}' already exists")
        self._core.add_options(*source.options, parent=parent)
        self._core.aliases.update(source.aliases)
        return self

    # ----------------------------------------------------------------------- #
    # Decorator API for registering actions and groups
    # ----------------------------------------------------------------------- #

    def _create_action_decorator(self, group=None):
        core = self._core

        class GroupProxy:
            def __init__(self, group):
                self.group = group

            def get(self):
                return self.group

            def add_options(self, *options):
                """Add options into this group through the manager's normal add
                path, so their names are registered and indexed (never append to
                ``get().options`` directly, which bypasses that)."""
                return core.add_options(*options, parent=self.group)

            def action_option(self, name=None, dependencies=None, needs=None, do_not_cache=False):
                def decorator(func):
                    new_option = ConfigOption(
                        name=name or func.__name__,
                        option_type=ConfigOptionType.ACTION,
                        default=func,
                        dependencies=dependencies,
                        needs=needs,
                        do_not_cache=do_not_cache,
                        description=func.__doc__ or ""
                    )
                    # Same add path as everything else: it enforces the global
                    # name uniqueness and _get index. `parent` places the action
                    # inside its group (or top level when there is no group).
                    core.add_options(new_option, parent=self.group)
                    return func
                return decorator
        return GroupProxy(group)

    def action_option(self, name=None, dependencies=None, needs=None, do_not_cache=False):
        """
        Create an action option.
        :param name: Optional action name, defaults to function name.
        :param dependencies: Optional dependency function.
        :param needs: Optional needs function.
        :param do_not_cache: Run the action every time instead of once per session.
        :return: Decorator that registers the action.
        """
        return self._create_action_decorator().action_option(name=name, dependencies=dependencies, needs=needs, do_not_cache=do_not_cache)

    def group_option(self, name, dependencies=None):
        """
        Create an option group.
        :param name: Group name.
        :param dependencies: Optional dependency expression or function.
        :return: GroupProxy object for adding action options.
        Usage:
            group = config.group_option("my_group", dependencies=None)

            @group.action_option()
            def my_action(config):
            '''Action description'''
            ...
        """
        group_option = ConfigOption(
            name=name,
            option_type=ConfigOptionType.GROUP,
            dependencies=dependencies,
            options=[]
        )
        self._core.add_options(group_option)
        return self._create_action_decorator(group=group_option)

    def save(self, output_file="pyconfix_output_config.json", output_diff=False, save_func=None):
        """Write the current configuration to ``output_file``.

        Writes the full dump, or only the diff from defaults when ``output_diff``
        is True, then invokes the optional ``save_func`` with the written data.
        Returns the data that was written.
        """
        config_data = self._core.diff() if output_diff else self._core.dump()
        serializer.write_config(output_file, config_data, save_func)
        return config_data

    def run(self, output_file="pyconfix_output_config.json", show_disabled=False, save_func=None,
            progress="plain", jobs=1):
        """
        Run the interactive TUI configuration process.

        Actions run at most ``jobs`` tasks at once. ``progress`` is how the menu
        shows them: ``"plain"`` shows their output, ``"list"`` a list of them.
        """
        from .tui import Tui
        Tui(self, output_file=output_file, show_disabled=show_disabled, save_func=save_func,
            progress=progress, jobs=jobs).run()
