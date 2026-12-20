# MIT License
#
# Copyright 2025 Nemesis
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

"""Curses front-end for pyconfix.

Owns all terminal interaction, including the keybindings. A :class:`Tui` is
driven by the runner (``app``) and reaches back into it for every piece of logic
— building the visible list, availability, toggling/collapsing, executing
actions, and persisting via ``app.save``. Importing this module is the only place
that pulls in curses, so core/serializer/runner stay usable headless.
"""

import curses
import curses.textpad
import curses.ascii
import os
import textwrap
import time
from functools import cached_property

from .option import ConfigOptionType


class Tui:
    # Keybindings are a terminal concern and live here.
    save_key = ord('s')
    save_diff_key = ord('d')
    quite_key = ord('q')
    collapse_key = ord('c')
    search_key = ord('/')
    help_key = ord('h')
    abort_key = 1  # Ctrl+A
    description_key = 4  # Ctrl+D
    # Task view symbols: spinner, done, failed, title, separator.
    # ASCII for terminals that can't show Unicode.
    unicode_symbols = ("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", "✓", "✗", "▶", "·")
    ascii_symbols = ("|/-\\", "+", "x", ">", "-")

    def __init__(self, app, output_file, show_disabled=False, save_func=None, show_tasks=False, jobs=1):
        self.app = app
        self.output_file = output_file
        self.show_disabled = show_disabled
        self.save_func = save_func
        # Test mode: show running tasks instead of their output.
        self.show_tasks = show_tasks
        self.jobs = jobs

    @cached_property
    def session(self):
        """Evaluation session shared by redraws until something changes a value."""
        return self.app.create_evaluation_session()

    def run(self):
        """Run the main interactive loop using curses."""
        curses.wrapper(self._menu_loop)

    def _show_help(self, stdscr):
        app = self.app
        help_text = [
            "Help Page",
            "",
             "Keybindings:",
             "  Navigate                  : Arrow Up/Down",
             "  Select/Toggle option      : Enter",
            f"  Save configuration        : {curses.keyname(self.save_key).decode()}",
            f"  Save diff configuration   : {curses.keyname(self.save_diff_key).decode()}",
            f"  Quit                      : {curses.keyname(self.quite_key).decode()}",
            f"  Collapse/Expand group     : {curses.keyname(self.collapse_key).decode()}",
            f"  Search                    : {curses.keyname(self.search_key).decode()}",
            f"  Show help page            : {curses.keyname(self.help_key).decode()}",
            f"  Show description          : {curses.keyname(self.description_key).decode()}",
            f"  Exit search               : {curses.keyname(self.abort_key).decode()}",
            f"  Exit input box            : {curses.keyname(self.abort_key).decode()}",
             "",
             "How it works:",
             "  - Use the arrow keys to navigate through the options.",
             "  - Press Enter to select or toggle an option.",
             "  - Options that depend on other options will be shown or hidden based on their dependencies.",
             "  - Use the search function to quickly find options by name.",
            f"  - Collapse/Expand groups : {curses.keyname(self.collapse_key).decode()}",
             ""
        ]

        start_index = 0
        while True:
            stdscr.clear()
            max_y, _ = stdscr.getmaxyx()
            display_limit = max(1, max_y - 3)
            if max_y > 2:
                stdscr.addstr(max_y - 2, 2, "Press 'q' to return to the menu or UP/DOWN to scroll")

            if max_y >= 4:
                for idx, line in enumerate(help_text[start_index:start_index + display_limit]):
                    stdscr.addstr(idx + 1, 2, line)

            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_UP and start_index > 0:
                start_index -= 1
            elif key == curses.KEY_DOWN and start_index < len(help_text) - display_limit:
                start_index += 1
            elif key == curses.KEY_RESIZE:
                max_y, _ = stdscr.getmaxyx()
                display_limit = max_y - 2
            elif key == ord('q') or key == self.abort_key:
                break

    def _description_page(self, stdscr, option):
        start_index = 0
        while True:
            stdscr.clear()
            stdscr.border(0)
            stdscr.addstr(0, 2, f" {option.name} ")
            max_y, max_x = stdscr.getmaxyx()
            display_limit = max(1, max_y - 3)

            content = [
                "",
                "Dependencies ",
                (option.dependencies if not callable(option.dependencies) else "<function>") if option.dependencies else "No dependencies",
                "",
                "Description ",
                option.description if option.description else "No description available"
            ]

            if max_y > 2:
                stdscr.addstr(max_y - 2, 2, "Press 'q' to return to the menu or UP/DOWN to scroll")

            wrapped_content = []
            for line in content:
                if line == "":
                    wrapped_content.append(line)
                else:
                    wrapped_content.extend(textwrap.wrap(line, max_x - 4))

            if max_y >= 4:
                for idx, line in enumerate(wrapped_content[start_index:start_index + display_limit]):
                    stdscr.addstr(idx + 1, 2, line)

            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_UP and start_index > 0:
                start_index -= 1
            elif key == curses.KEY_DOWN and start_index < len(wrapped_content) - display_limit:
                start_index += 1
            elif key == curses.KEY_RESIZE:
                max_y, max_x = stdscr.getmaxyx()
                display_limit = max_y - 2
            elif key == ord('q'):
                break

    def _display_options(self, stdscr, flat_options, start_index, current_row, search_mode):
        max_y, max_x = stdscr.getmaxyx()
        display_limit = max_y - 4 if not search_mode else max_y - 6
        for idx in range(start_index, min(start_index + display_limit, len(flat_options))):
            option, depth = flat_options[idx]
            indicator = "[+]" if option.option_type == ConfigOptionType.GROUP and not option.expanded else "[-]" if option.option_type == ConfigOptionType.GROUP else ""
            name = f"{indicator} {option.name}" if option.option_type == ConfigOptionType.GROUP else option.name
            value = ""
            if option.option_type == ConfigOptionType.EXTERNAL:
                value = f"{option.value} [external]"
            elif option.value is None and option.option_type != ConfigOptionType.GROUP:
                value = "[disabled]"
            elif option.option_type == ConfigOptionType.ENUM:
                value = option.value[:10] + "..." if len(option.value) > 10 else option.value
            elif option.option_type == ConfigOptionType.BOOL:
                value = "True" if option.value else "False"
            elif option.option_type in [ConfigOptionType.INT, ConfigOptionType.STRING]:
                value = str(option.value)[:10] + "..." if len(str(option.value)) > 10 else str(option.value)
            display_text = f"{name}: {value}" if value != "" else name
            if option.option_type == ConfigOptionType.ACTION:
                display_text = f"({name})"
                if option.value is None:
                    display_text += " [disabled]"
            if len(display_text) > max_x - 2:
                display_text = display_text[:max_x - 5] + "..."
            if idx == current_row:
                stdscr.attron(curses.color_pair(1))
            stdscr.addstr(2 + idx - start_index, 2 + depth * 2, display_text)
            if idx == current_row:
                stdscr.attroff(curses.color_pair(1))

    def _refresh_option(self, option):
        """Return whether ``option`` is available, keeping its value in sync.

        The sync blanks or restores values, so it invalidates the session when
        it changes one: results cached so far may have read the old value.
        """
        available = self.session._is_option_available(option)
        previous_value = option.value
        self.app._sync_option_value(option, available)
        if option.value != previous_value:
            self.session.invalidate_cache()
        return available

    def _flatten_options(self, options, depth=0):
        flat_options = []
        for option in options:
            available = self._refresh_option(option)
            if not available and not self.show_disabled:
                continue
            flat_options.append((option, depth))
            if option.option_type == ConfigOptionType.GROUP and option.expanded:
                flat_options.extend(self._flatten_options(option.options, depth + 1))
        return flat_options

    def _search_options(self, options, query, depth=0):
        flat_options = []
        for option in options:
            available = self._refresh_option(option)
            if self.show_disabled or available:
                if option.option_type == ConfigOptionType.GROUP:
                    option.expanded = True
                if query.lower() in option.name.lower():
                    flat_options.extend(self._flatten_options([option], depth))
                elif option.option_type == ConfigOptionType.GROUP:
                    nested_options = self._search_options(option.options, query, depth + 1)
                    if nested_options:
                        flat_options.append((option, depth))
                        flat_options.extend(nested_options)
        return flat_options

    def _collapse_current_group(self, flat_options, current_row, search_mode):
        selected_option, _ = flat_options[current_row]
        if selected_option.option_type == ConfigOptionType.GROUP:
            selected_option.expanded = not selected_option.expanded
            if search_mode:
                for option, _ in flat_options:
                    if option in selected_option.options:
                        option.expanded = selected_option.expanded
            return current_row
        for idx, (option, _) in enumerate(flat_options):
            if option.option_type == ConfigOptionType.GROUP and option.expanded and selected_option in option.options:
                option.expanded = False
                return idx
        return current_row

    def _menu_loop(self, stdscr):
        app = self.app
        curses.curs_set(0)
        stdscr.keypad(True)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_WHITE)
        current_row = 0
        search_mode, search_query = False, ""
        start_index = 0

        while True:
            stdscr.clear()
            stdscr.border(0)
            stdscr.addstr(0, 2, f" {app.config_name or 'Unnamed'} ")
            max_y, max_x = stdscr.getmaxyx()
            if not search_mode and max_y > 2:
                info = f"'{curses.keyname(self.quite_key).decode()}': Exit, '{curses.keyname(self.save_key).decode()}': Save, '{curses.keyname(self.collapse_key).decode()}': Collapse Group, '/': Search, '{curses.keyname(self.help_key).decode()}': Help"
                stdscr.addstr(max_y - 2, 2, info[:max_x - 5])

            flat_options = self._search_options(app.options, search_query) if search_mode else self._flatten_options(app.options)
            if current_row >= len(flat_options):
                current_row = len(flat_options) - 1
            if current_row < 0:
                current_row = 0
            if current_row < start_index:
                start_index = current_row
            elif current_row >= start_index + (max_y - 6 if search_mode else max_y - 5):
                start_index = current_row - (max_y - 7 if search_mode else max_y - 6)

            self._display_options(stdscr, flat_options, start_index, current_row, search_mode)
            if search_mode:
                if max_y > 3:
                    stdscr.addstr(max_y - 3, 2, f"Search: {search_query}")
                if max_y > 2:
                    stdscr.addstr(max_y - 2, 2, f"Press {curses.keyname(self.abort_key).decode()} to abort search")
            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_RESIZE:
                continue
            if search_mode:
                if key in (curses.KEY_BACKSPACE, 127):
                    search_query = search_query[:-1]
                elif key == self.abort_key:
                    stdscr.timeout(100)
                    if stdscr.getch() == -1:
                        search_mode, search_query = False, ""
                    stdscr.timeout(-1)
                elif 32 <= key <= 126:
                    search_query += chr(key)
                elif key in (curses.KEY_UP, curses.KEY_DOWN):
                    if key == curses.KEY_UP and current_row > 0:
                        current_row -= 1
                    elif key == curses.KEY_DOWN and current_row < len(flat_options) - 1:
                        current_row += 1
                elif key in (curses.KEY_ENTER, 10, 13):
                    self._handle_enter(flat_options, current_row, stdscr, search_mode)
                elif key == self.description_key:
                    selected_option, _ = flat_options[current_row]
                    self._description_page(stdscr, selected_option)
            else:
                if key in (curses.KEY_UP, curses.KEY_DOWN):
                    if key == curses.KEY_UP and current_row > 0:
                        current_row -= 1
                        if current_row < start_index:
                            start_index -= 1
                    elif key == curses.KEY_DOWN and current_row < len(flat_options) - 1:
                        current_row += 1
                        if current_row >= start_index + max_y - 4:
                            start_index += 1
                elif key in (curses.KEY_ENTER, 10, 13):
                    self._handle_enter(flat_options, current_row, stdscr, search_mode)
                elif key == self.save_key:
                    self._save_config(stdscr, False)
                elif key == self.save_diff_key:
                    self._save_config(stdscr, True)
                elif key == self.quite_key or key == self.abort_key:
                    break
                elif key == self.collapse_key:
                    current_row = self._collapse_current_group(flat_options, current_row, search_mode)
                elif key == self.search_key:
                    search_mode, search_query, current_row = True, "", 0
                elif key == self.help_key:
                    self._show_help(stdscr)
                elif key == self.description_key:
                    selected_option, _ = flat_options[current_row]
                    self._description_page(stdscr, selected_option)

    def _handle_enter(self, flat_options, row, stdscr, search_mode):
        if not flat_options:
            return
        selected_option, _ = flat_options[row]
        if selected_option.option_type == ConfigOptionType.GROUP:
            if not search_mode:
                selected_option.expanded = not selected_option.expanded
                return
        # If value is None, the option is diasabled, skip
        if selected_option.value is None:
            return
        if selected_option.option_type == ConfigOptionType.EXTERNAL:
            return
        if selected_option.option_type == ConfigOptionType.BOOL:
            selected_option.value = not selected_option.value
        elif selected_option.option_type in [ConfigOptionType.INT, ConfigOptionType.STRING]:
            self._edit_option(stdscr, selected_option)
        elif selected_option.option_type == ConfigOptionType.ENUM:
            self._edit_multiple_choice_option(stdscr, selected_option)
        elif selected_option.option_type == ConfigOptionType.ACTION and self.show_tasks:
            self._watch_action(stdscr, selected_option)
        elif selected_option.option_type == ConfigOptionType.ACTION:
            curses.echo()
            curses.nocbreak()
            stdscr.keypad(False)
            curses.endwin()
            self.app._execute_action(selected_option)
            stdscr = curses.initscr()
            curses.noecho()
            curses.cbreak()
            stdscr.keypad(True)
        self.session.invalidate_cache()

    def _watch_action(self, stdscr, option):
        """Run ``option`` and list its tasks until it ends.

        Task output goes to /dev/null; stdout points at the terminal only while
        drawing.
        """
        if curses.has_colors():
            curses.init_pair(2, curses.COLOR_CYAN, -1)
            curses.init_pair(3, curses.COLOR_GREEN, -1)
            curses.init_pair(4, curses.COLOR_RED, -1)
        try:
            "".join(self.unicode_symbols).encode(stdscr.encoding)
            self.symbols = self.unicode_symbols
        except (UnicodeEncodeError, LookupError):
            self.symbols = self.ascii_symbols
        session = self.app.create_evaluation_session(jobs=self.jobs)
        start = time.monotonic()
        future = session.runner.submit(session.get(option.name))
        tasks = {}  # name -> [started, ended, ok], as first seen
        quiet = os.open(os.devnull, os.O_WRONLY)
        screen, errors = os.dup(1), os.dup(2)
        os.dup2(quiet, 1)
        os.dup2(quiet, 2)
        stdscr.nodelay(True)
        try:
            frame = 0
            while True:
                finished = future.done()
                now = time.monotonic()
                for (kind, name), task in list(session.cache.items()):
                    if kind != "action":
                        continue
                    row = tasks.setdefault(name, [now, None, None])
                    if task.done() and row[1] is None:
                        row[1:] = [now, task.exception() is None and bool(task.result())]
                self._draw_tasks(stdscr, option, session.runner.cancelled, tasks, start, now, frame,
                                 future if finished else None)
                # Repaint everything, so output that slipped through is gone next frame.
                stdscr.redrawwin()
                os.dup2(screen, 1)
                stdscr.refresh()
                key = stdscr.getch()
                os.dup2(quiet, 1)
                if key in (self.quite_key, self.abort_key):
                    session.runner.cancel()
                if finished:
                    break
                frame += 1
                time.sleep(0.1)
        finally:
            stdscr.nodelay(False)
            os.dup2(screen, 1)
            os.dup2(errors, 2)
            for fd in (quiet, screen, errors):
                os.close(fd)
        stdscr.getch()

    def _draw_tasks(self, stdscr, option, cancelled, tasks, start, now, frame, outcome):
        """Title bar, one row per task, and a status line."""
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        width = max_x - 1
        if max_y < 4 or width < 20:
            return
        dim, bold = curses.A_DIM, curses.A_BOLD
        spinner, done, fail, arrow, dot = self.symbols
        running = sum(1 for _, ended, _ in tasks.values() if ended is None)
        failed = sum(1 for _, ended, ok in tasks.values() if ended is not None and not ok)

        title = f" {arrow} {option.name}"
        info = f"jobs {self.jobs} {dot} {now - start:.1f}s "
        stdscr.addnstr(0, 0, title + info.rjust(width - len(title)), width, curses.color_pair(1) | bold)

        rows = sorted(tasks.items(), key=lambda item: item[1][0])
        for y, (name, (started, ended, ok)) in enumerate(rows[:max_y - 4], start=2):
            if ended is None:
                mark, style = spinner[frame % len(spinner)], curses.color_pair(2) | bold
            else:
                mark, style = (done, curses.color_pair(3)) if ok else (fail, curses.color_pair(4))
            took = f"{(ended or now) - started:.1f}s"
            stdscr.addstr(y, 2, mark, style)
            stdscr.addnstr(y, 4, name, width - len(took) - 6, 0 if ended is None else dim)
            stdscr.addstr(y, width - len(took) - 1, took, dim)

        key = curses.keyname(self.quite_key).decode()
        if outcome is None and cancelled:
            status, style = f" Cancelling {dot} waiting for {running} running", curses.color_pair(4) | bold
        elif outcome is None:
            status = f" {running} running {dot} {len(tasks) - running - failed} done {dot} {failed} failed {dot} {key} cancel"
            style = dim
        elif cancelled:
            status, style = f" {fail} {option.name} cancelled {dot} press any key", curses.color_pair(4) | bold
        elif outcome.exception() is not None:
            status = f" {fail} {option.name} failed: {outcome.exception()!r} {dot} press any key"
            style = curses.color_pair(4) | bold
        else:
            ok = bool(outcome.result())
            status = f" {done if ok else fail} {option.name} {'finished' if ok else 'failed'} in {now - start:.1f}s {dot} press any key"
            style = curses.color_pair(3 if ok else 4) | bold
        stdscr.addnstr(max_y - 1, 0, status, width, style)

    def _edit_option(self, stdscr, option):
        if option.value is None:
            return
        original_value = option.value
        curses.curs_set(1)

        def redraw_window():
            stdscr.clear()
            max_y, max_x = stdscr.getmaxyx()

            start_y = 1
            start_x = 2
            end_y = max_y - 3
            end_x = max_x - 3

            # Create the outer box
            curses.textpad.rectangle(
                stdscr,
                start_y,     # uly
                start_x,     # ulx
                end_y,       # lry
                end_x        # lrx
            )

            # Create edit window
            editwin = curses.newwin(
                end_y - start_y - 2,   # nlines
                end_x - start_x - 2,   # ncols
                start_y + 1,           # begin_y
                start_x + 1            # begin_x
            )

            # Add title and instructions if there's room
            if max_y > 1:
                stdscr.addstr(0, 2, f"Editing - {option.name} "[:max_x-4])
            if max_y > 3:
                stdscr.addstr(max_y - 2, 2, f"Press {curses.keyname(self.abort_key).decode()} to abort "[:max_x-4])

            stdscr.refresh()
            editwin.move(0, 0)
            editwin.clrtoeol()
            editwin.addstr(0, 0, str(option.value))
            editwin.refresh()

            return editwin

        editwin = redraw_window()

        def validate_input(ch):
            if ch == curses.KEY_RESIZE:
                nonlocal editwin
                editwin = redraw_window()
                return -1  # Special value to indicate resize
            elif ch == self.abort_key:
                raise KeyboardInterrupt
            elif ch in (curses.ascii.CR, curses.ascii.NL):
                return 7
            return ch

        box = curses.textpad.Textbox(editwin, insert_mode=True)

        try:
            content = box.edit(validate_input)
        except KeyboardInterrupt:
            option.value = original_value
            curses.curs_set(0)
            return

        # Only update if not aborted
        try:
            new_value = content.replace('\n', '').strip()
            if option.option_type == ConfigOptionType.INT:
                # Handle hex format
                if new_value.lower().startswith('0x'):
                    option.value = int(new_value, 16)
                # Handle binary format
                elif new_value.lower().startswith('0b'):
                    option.value = int(new_value, 2)
                # Handle decimal format
                else:
                    option.value = int(new_value)
            elif option.option_type == ConfigOptionType.STRING:
                option.value = new_value
        except ValueError:
            option.value = original_value

        curses.curs_set(0)

    def _edit_multiple_choice_option(self, stdscr, option):
        curses.curs_set(0)
        max_y, max_x = stdscr.getmaxyx()
        current_choice = option.choices.index(option.value) if option.value is not None else 0
        original_choice = option.value
        while True:
            stdscr.clear()
            stdscr.addstr(0, 2, f"Editing - {option.name} "[:max_x-4])
            stdscr.addstr(curses.LINES - 2, 2, f"Press {curses.keyname(self.abort_key).decode()} abort ")
            for idx, choice in enumerate(option.choices):
                if idx == current_choice:
                    stdscr.attron(curses.color_pair(1))
                if 3 + idx < stdscr.getmaxyx()[0]:
                    stdscr.addstr(3 + idx, 4, " " * (len(choice) + 4))
                    stdscr.addstr(3 + idx, 4, choice)
                if idx == current_choice:
                    stdscr.attroff(curses.color_pair(1))
            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_UP and current_choice > 0:
                current_choice -= 1
            elif key == curses.KEY_DOWN and current_choice < len(option.choices) - 1:
                current_choice += 1
            elif key in (curses.KEY_ENTER, 10, 13):
                option.value = option.choices[current_choice]
                break
            elif key == self.abort_key:
                option.value = original_choice
                break

    def _save_config(self, stdscr, output_diff):
        self.app.save(self.output_file, output_diff, self.save_func)
        stdscr.clear()
        stdscr.addstr(0, 0, "Configuration saved successfully.")
        stdscr.addstr(1, 0, "Press any key to continue.")
        stdscr.refresh()
        stdscr.getch()
