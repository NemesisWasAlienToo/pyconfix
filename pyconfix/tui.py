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
import sys
import textwrap
import time
from functools import cached_property

from .option import ConfigOptionType
from .tasks import _colored


class Tui:
    # Keybindings are a terminal concern and live here.
    save_key = ord('s')
    save_diff_key = ord('d')
    quite_key = ord('q')
    collapse_key = ord('c')
    search_key = ord('/')
    help_key = ord('h')
    progress_key = ord('p')
    abort_key = 1  # Ctrl+A
    description_key = 4  # Ctrl+D
    # ASCII for terminals that can't show Unicode.
    unicode_symbols = dict(spinner="⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", done="✓", failed="✗", action="◆", dot="·",
                           open="▾", closed="▸", chosen="●", choice="○", more="…", move="↑↓")
    ascii_symbols = dict(spinner="|/-\\", done="+", failed="x", action="*", dot="-",
                         open="-", closed="+", chosen="*", choice=" ", more="...", move="up/down")

    def __init__(self, app, output_file, show_disabled=False, save_func=None, progress="plain", jobs=1):
        self.app = app
        self.output_file = output_file
        self.show_disabled = show_disabled
        self.save_func = save_func
        # "plain" shows running tasks' output, "list" a list of the tasks.
        self.progress = progress
        self.jobs = jobs
        # (text, style) shown in the footer until the next key.
        self.message = None

    @cached_property
    def session(self):
        """Evaluation session shared by redraws until something changes a value."""
        return self.app.create_evaluation_session()

    def run(self):
        """Run the main interactive loop using curses."""
        curses.wrapper(self._menu_loop)

    # ------------------------------------------------------------------ #
    # Drawing: every screen is a title bar, content from row 2, a footer.
    # ------------------------------------------------------------------ #

    def _setup_style(self, stdscr):
        """Pick the colors and symbols the terminal can show."""
        bold, reverse = curses.A_BOLD, curses.A_REVERSE
        self.style = dict(bar=reverse | bold, selected=reverse, accent=bold, ok=bold, error=bold)
        if curses.has_colors():
            curses.start_color()
            try:
                curses.use_default_colors()
                background = -1
            except curses.error:
                background = curses.COLOR_BLACK
            pairs = [(curses.COLOR_BLACK, curses.COLOR_WHITE), (curses.COLOR_CYAN, background),
                     (curses.COLOR_GREEN, background), (curses.COLOR_RED, background),
                     (curses.COLOR_BLACK, curses.COLOR_CYAN)]
            for number, (fg, bg) in enumerate(pairs, start=1):
                curses.init_pair(number, fg, bg)
            pair = curses.color_pair
            self.style = dict(bar=pair(1) | bold, accent=pair(2), ok=pair(3), error=pair(4), selected=pair(5))
        try:
            "".join(self.unicode_symbols.values()).encode(stdscr.encoding)
            self.symbols = self.unicode_symbols
        except (UnicodeEncodeError, LookupError):
            self.symbols = self.ascii_symbols

    def _keyname(self, key):
        return curses.keyname(key).decode()

    def _fit(self, text, width):
        """``text`` cut to ``width`` characters, with an ellipsis if cut."""
        if len(text) <= width:
            return text
        more = self.symbols["more"]
        return text[:width - len(more)] + more if width > len(more) else text[:max(0, width)]

    def _put(self, stdscr, y, x, text, style=0):
        """Write ``text`` at ``y, x``, cut at the screen's edge."""
        max_y, max_x = stdscr.getmaxyx()
        if 0 <= y < max_y and 0 <= x < max_x - 1 and text:
            stdscr.addnstr(y, x, text, max_x - 1 - x, style)

    def _frame(self, stdscr, title, info="", hints=()):
        """Clear the screen, then draw the title bar and the footer.

        ``hints`` are (key, action) pairs; a message replaces them. Returns
        False if the screen is too small for anything else.
        """
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        width = max_x - 1
        if max_y < 4 or width < 20:
            self._put(stdscr, 0, 0, "Window too small")
            return False
        info = f"{info} " if info else ""
        title = self._fit(f" {title} ", width - len(info))
        self._put(stdscr, 0, 0, title + info.rjust(width - len(title)), self.style["bar"])
        if self.message:
            text, style = self.message
            self._put(stdscr, max_y - 1, 1, text, style | curses.A_BOLD)
            return True
        x = 1
        for index, (key, action) in enumerate(hints):
            parts = [(f" {self.symbols['dot']} ", curses.A_DIM)] if index else []
            for text, style in parts + [(key, curses.A_BOLD), (f" {action}", curses.A_DIM)]:
                self._put(stdscr, max_y - 1, x, text, style)
                x += len(text)
        return True

    def _pager(self, stdscr, title, info, lines):
        """Show ``lines(width)``, a list of rows of (text, style) parts, until
        the quit or abort key."""
        top = 0
        while True:
            max_y, max_x = stdscr.getmaxyx()
            rows = lines(max_x - 1)
            height = max(1, max_y - 4)
            top = max(0, min(top, len(rows) - height))
            hints = [(self.symbols["move"], "scroll"), (self._keyname(self.quite_key), "back")]
            if self._frame(stdscr, title, info, hints):
                for y, parts in enumerate(rows[top:top + height], start=2):
                    x = 2
                    for text, style in parts:
                        self._put(stdscr, y, x, text, style)
                        x += len(text)
            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_UP:
                top -= 1
            elif key == curses.KEY_DOWN:
                top += 1
            elif key in (self.quite_key, self.abort_key):
                return

    def _show_help(self, stdscr):
        key = self._keyname
        keys = [
            (self.symbols["move"], "Move"),
            ("enter", "Toggle, edit or run"),
            (key(self.collapse_key), "Collapse or expand a group"),
            (key(self.search_key), "Search by name"),
            (key(self.description_key), "Show the description"),
            (key(self.save_key), "Save the configuration"),
            (key(self.save_diff_key), "Save only the changes from defaults"),
            (key(self.progress_key), "Show running tasks as output or as a list"),
            (key(self.help_key), "Show this help"),
            (key(self.abort_key), "Close search or an editor"),
            (key(self.quite_key), "Quit"),
        ]
        notes = [
            "Options appear and disappear as the options they depend on change.",
            "Search keeps the groups of matching options open.",
        ]

        def lines(width):
            rows = [[("Keys", curses.A_BOLD)]]
            rows += [[(f"  {k:<10}", self.style["accent"]), (text, 0)] for k, text in keys]
            rows += [[], [("Notes", curses.A_BOLD)]]
            for note in notes:
                for index, line in enumerate(textwrap.wrap(note, max(10, width - 8))):
                    bullet = self.symbols["dot"] if index == 0 else " "
                    rows.append([(f"  {bullet} {line}", curses.A_DIM)])
            return rows

        self._pager(stdscr, "Help", self.app.config_name or "", lines)

    def _description_page(self, stdscr, option):
        dependencies = option.dependencies
        if callable(dependencies):
            dependencies = "<function>"
        sections = [("Dependencies", dependencies or "None"),
                    ("Description", option.description or "No description")]

        def lines(width):
            rows = []
            for heading, text in sections:
                rows.append([(heading, curses.A_BOLD)])
                rows += [[(f"  {line}", 0)] for line in textwrap.wrap(str(text), max(10, width - 6))]
                rows.append([])
            return rows

        self._pager(stdscr, option.name, option.option_type.value, lines)

    def _value_text(self, option):
        """The value column for ``option``, and its style."""
        kind = option.option_type
        if kind == ConfigOptionType.GROUP:
            return "", 0
        if option.value is None:
            return "disabled", curses.A_DIM
        if kind == ConfigOptionType.ACTION:
            return "", 0
        if kind == ConfigOptionType.BOOL:
            return ("on", self.style["ok"]) if option.value else ("off", curses.A_DIM)
        return str(option.value), 0

    def _draw_option(self, stdscr, y, option, depth, selected):
        width = stdscr.getmaxyx()[1] - 1
        kind = option.option_type
        disabled = option.value is None and kind != ConfigOptionType.GROUP
        marker, marker_style = "", 0
        if kind == ConfigOptionType.GROUP:
            marker = self.symbols["open" if option.expanded else "closed"]
        elif kind == ConfigOptionType.ACTION:
            marker, marker_style = self.symbols["action"], self.style["accent"]
        name_style = curses.A_BOLD if kind == ConfigOptionType.GROUP else 0
        if disabled:
            marker_style = name_style = curses.A_DIM
        value, value_style = self._value_text(option)
        if selected:
            # One bar across the row; colors inside it would clash.
            bar = self.style["selected"]
            self._put(stdscr, y, 0, " " * width, bar)
            marker_style, name_style, value_style = bar, bar | curses.A_BOLD, bar
        x = 2 + depth * 2
        # The option's kind, dimmed, in a column on the far right, wide enough
        # for the longest kind; the value goes right before it.
        tag = "[task]" if kind == ConfigOptionType.ACTION else f"[{kind.value}]"
        tag_x = width - 1 - len("[external]")
        value = self._fit(value, max(0, width // 3))
        value_x = tag_x - 2 - len(value)
        self._put(stdscr, y, x, marker, marker_style)
        self._put(stdscr, y, x + 2, self._fit(option.name, value_x - x - 3), name_style)
        self._put(stdscr, y, value_x, value, value_style)
        self._put(stdscr, y, tag_x, tag, value_style if selected else curses.A_DIM)

    def _draw_menu(self, stdscr, flat_options, start_index, current_row, search_mode, search_query):
        key = self._keyname
        move = self.symbols["move"]
        if search_mode:
            hints = [(move, "move"), ("enter", "select"), (key(self.abort_key), "close search")]
        else:
            hints = [(move, "move"), ("enter", "select"), (key(self.search_key), "search"),
                     (key(self.save_key), "save"), (key(self.help_key), "help"),
                     (key(self.quite_key), "quit")]
        position = f"{current_row + 1}/{len(flat_options)}" if flat_options else ""
        if not self._frame(stdscr, self.app.config_name or "Unnamed", position, hints):
            return
        max_y = stdscr.getmaxyx()[0]
        if search_mode:
            self._put(stdscr, max_y - 2, 1, "/", self.style["accent"] | curses.A_BOLD)
            self._put(stdscr, max_y - 2, 3, search_query)
        if not flat_options:
            self._put(stdscr, 2, 4, "No matches" if search_mode else "No options", curses.A_DIM)
        visible = flat_options[start_index:start_index + max(1, max_y - 4)]
        for y, (option, depth) in enumerate(visible, start=2):
            self._draw_option(stdscr, y, option, depth, start_index + y - 2 == current_row)

    # ------------------------------------------------------------------ #
    # Option list
    # ------------------------------------------------------------------ #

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
        self._setup_style(stdscr)
        current_row = start_index = 0
        search_mode, search_query = False, ""

        while True:
            flat_options = self._search_options(app.options, search_query) if search_mode else self._flatten_options(app.options)
            current_row = max(0, min(current_row, len(flat_options) - 1))
            # Scroll just enough to keep the current row on screen.
            height = max(1, stdscr.getmaxyx()[0] - 4)
            start_index = max(0, min(start_index, len(flat_options) - height))
            start_index = min(max(start_index, current_row - height + 1), current_row)
            self._draw_menu(stdscr, flat_options, start_index, current_row, search_mode, search_query)
            stdscr.refresh()
            key = stdscr.getch()
            self.message = None
            if key == curses.KEY_RESIZE:
                continue
            if key == curses.KEY_UP:
                current_row -= 1
            elif key == curses.KEY_DOWN:
                current_row += 1
            elif key in (curses.KEY_ENTER, 10, 13):
                self._handle_enter(flat_options, current_row, stdscr, search_mode)
            elif key == self.description_key:
                if flat_options:
                    self._description_page(stdscr, flat_options[current_row][0])
            elif search_mode:
                if key in (curses.KEY_BACKSPACE, 127):
                    search_query = search_query[:-1]
                elif key == self.abort_key:
                    stdscr.timeout(100)
                    if stdscr.getch() == -1:
                        search_mode, search_query = False, ""
                    stdscr.timeout(-1)
                elif 32 <= key <= 126:
                    search_query += chr(key)
            elif key == self.save_key:
                self._save_config(False)
            elif key == self.save_diff_key:
                self._save_config(True)
            elif key == self.quite_key or key == self.abort_key:
                break
            elif key == self.collapse_key:
                if flat_options:
                    current_row = self._collapse_current_group(flat_options, current_row, search_mode)
            elif key == self.search_key:
                search_mode, search_query, current_row = True, "", 0
            elif key == self.progress_key:
                self.progress = "list" if self.progress == "plain" else "plain"
                self.message = (f"Running tasks show as {'a list' if self.progress == 'list' else 'output'}", 0)
            elif key == self.help_key:
                self._show_help(stdscr)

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
        elif selected_option.option_type == ConfigOptionType.ACTION and self.progress == "list":
            self._watch_action(stdscr, selected_option)
        elif selected_option.option_type == ConfigOptionType.ACTION:
            curses.echo()
            curses.nocbreak()
            stdscr.keypad(False)
            curses.endwin()
            self._run_in_terminal(selected_option)
            stdscr = curses.initscr()
            curses.noecho()
            curses.cbreak()
            stdscr.keypad(True)
        self.session.invalidate_cache()

    # ------------------------------------------------------------------ #
    # Running tasks
    # ------------------------------------------------------------------ #

    def _run_in_terminal(self, option):
        """Run ``option`` with its output on the terminal, then wait for Enter,
        so the output stays until you have read it."""
        symbols = self.symbols
        session = self.app.create_evaluation_session(jobs=self.jobs)
        start = time.monotonic()
        try:
            ok = session.get(option.name)() is not False
            took = f"in {time.monotonic() - start:.1f}s"
            if ok:
                line = f"{symbols['done']} {option.name} finished {took}"
            else:
                causes = [cause for cause in session.failed_tasks() if cause != option.name]
                reason = " due to " + ", ".join(f"'{cause}'" for cause in causes) if causes else ""
                line = f"{symbols['failed']} {option.name} failed {took}{reason}"
        except KeyboardInterrupt:
            # The session has already stopped the running tasks.
            ok, line = False, f"{symbols['failed']} {option.name} cancelled"
        if _colored(sys.stdout):
            line = f"\033[1;{'32' if ok else '31'}m{line}\033[0m"
        try:
            input(f"\n{line} {symbols['dot']} press Enter ")
        except (KeyboardInterrupt, EOFError):
            pass  # Ctrl+C returns to the menu too.

    def _watch_action(self, stdscr, option):
        """Run ``option`` and list its tasks until it ends.

        Task output goes to /dev/null; stdout points at the terminal only while
        drawing.
        """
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
                try:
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
                except KeyboardInterrupt:
                    os.dup2(quiet, 1)
                    session.runner.cancel()  # Ctrl+C works like the cancel key.
        finally:
            stdscr.nodelay(False)
            os.dup2(screen, 1)
            os.dup2(errors, 2)
            for fd in (quiet, screen, errors):
                os.close(fd)
        try:
            stdscr.getch()
        except KeyboardInterrupt:
            pass  # Any key closes the list, Ctrl+C too.

    def _draw_tasks(self, stdscr, option, cancelled, tasks, start, now, frame, outcome):
        """Title bar, one row per task, and a status line."""
        symbols, style = self.symbols, self.style
        dot, fail = symbols["dot"], symbols["failed"]
        info = f"jobs {self.jobs} {dot} {now - start:.1f}s"
        if not self._frame(stdscr, f"{symbols['action']} {option.name}", info):
            return
        max_y, max_x = stdscr.getmaxyx()
        width = max_x - 1
        running = sum(1 for _, ended, _ in tasks.values() if ended is None)
        failed = sum(1 for _, ended, ok in tasks.values() if ended is not None and not ok)

        rows = sorted(tasks.items(), key=lambda item: item[1][0])
        for y, (name, (started, ended, ok)) in enumerate(rows[:max_y - 4], start=2):
            if ended is None:
                spinner = symbols["spinner"]
                mark, mark_style = spinner[frame % len(spinner)], style["accent"] | curses.A_BOLD
            else:
                mark, mark_style = (symbols["done"], style["ok"]) if ok else (fail, style["error"])
            took = f"{(ended or now) - started:.1f}s"
            self._put(stdscr, y, 2, mark, mark_style)
            self._put(stdscr, y, 4, self._fit(name, width - len(took) - 6), 0 if ended is None else curses.A_DIM)
            self._put(stdscr, y, width - len(took) - 1, took, curses.A_DIM)

        key = self._keyname(self.quite_key)
        if outcome is None and cancelled:
            status, status_style = f"Cancelling {dot} waiting for {running} running", style["error"] | curses.A_BOLD
        elif outcome is None:
            done = len(tasks) - running - failed
            status = f"{running} running {dot} {done} done {dot} {failed} failed {dot} {key} cancel"
            status_style = curses.A_DIM
        elif cancelled:
            status, status_style = f"{fail} {option.name} cancelled {dot} press any key", style["error"] | curses.A_BOLD
        elif outcome.exception() is not None:
            status = f"{fail} {option.name} failed: {outcome.exception()!r} {dot} press any key"
            status_style = style["error"] | curses.A_BOLD
        else:
            ok = bool(outcome.result())
            mark = symbols["done"] if ok else fail
            status = f"{mark} {option.name} {'finished' if ok else 'failed'} in {now - start:.1f}s {dot} press any key"
            status_style = style["ok" if ok else "error"] | curses.A_BOLD
        self._put(stdscr, max_y - 1, 1, status, status_style)

    # ------------------------------------------------------------------ #
    # Editors
    # ------------------------------------------------------------------ #

    def _edit_option(self, stdscr, option):
        if option.value is None:
            return
        original_value = option.value
        curses.curs_set(1)
        info = option.option_type.value
        if option.option_type == ConfigOptionType.INT:
            info += f" {self.symbols['dot']} 0x hex {self.symbols['dot']} 0b binary"
        hints = [("enter", "save"), (self._keyname(self.abort_key), "cancel")]

        def redraw_window():
            self._frame(stdscr, f"Edit {self.symbols['dot']} {option.name}", info, hints)
            max_y, max_x = stdscr.getmaxyx()
            start_y, start_x = 2, 2
            end_y, end_x = max(max_y - 3, start_y + 2), max(max_x - 3, start_x + 2)
            stdscr.attron(self.style["accent"])
            curses.textpad.rectangle(stdscr, start_y, start_x, end_y, end_x)
            stdscr.attroff(self.style["accent"])
            editwin = curses.newwin(end_y - start_y - 1, end_x - start_x - 1, start_y + 1, start_x + 1)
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
        choices = option.choices
        current_choice = choices.index(option.value) if option.value is not None else 0
        original_choice = option.value
        symbols = self.symbols
        hints = [(symbols["move"], "move"), ("enter", "select"), (self._keyname(self.abort_key), "cancel")]
        top = 0
        while True:
            max_y, max_x = stdscr.getmaxyx()
            height = max(1, max_y - 4)
            top = min(max(top, current_choice - height + 1), current_choice)
            title = f"Edit {symbols['dot']} {option.name}"
            if self._frame(stdscr, title, f"{current_choice + 1}/{len(choices)}", hints):
                width = max_x - 1
                for y, index in enumerate(range(top, min(top + height, len(choices))), start=2):
                    mark = symbols["chosen" if choices[index] == original_choice else "choice"]
                    mark_style, name_style = self.style["accent"], 0
                    if index == current_choice:
                        bar = self.style["selected"]
                        self._put(stdscr, y, 0, " " * width, bar)
                        mark_style, name_style = bar, bar | curses.A_BOLD
                    self._put(stdscr, y, 2, mark, mark_style)
                    self._put(stdscr, y, 4, self._fit(choices[index], width - 5), name_style)
            stdscr.refresh()
            key = stdscr.getch()
            if key == curses.KEY_UP and current_choice > 0:
                current_choice -= 1
            elif key == curses.KEY_DOWN and current_choice < len(choices) - 1:
                current_choice += 1
            elif key in (curses.KEY_ENTER, 10, 13):
                option.value = choices[current_choice]
                break
            elif key == self.abort_key:
                option.value = original_choice
                break

    def _save_config(self, output_diff):
        self.app.save(self.output_file, output_diff, self.save_func)
        saved = "changes" if output_diff else "configuration"
        self.message = (f"{self.symbols['done']} Saved {saved} to {self.output_file}", self.style["ok"])
