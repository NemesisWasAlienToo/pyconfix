# MIT License
#
# Copyright 2025 Nemesis
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

"""Runs tasks on worker threads, so the calling thread stays free."""

import concurrent.futures
import os
import signal
import subprocess
import threading


class TaskRunner:
    """Runs tasks on worker threads, at most ``jobs`` at a time.

    Each task gets its own worker. A task waiting on other tasks frees its place
    meanwhile, so nested tasks can't deadlock.
    """

    def __init__(self, jobs=1):
        if jobs < 1:
            raise ValueError(f"jobs must be at least 1, not {jobs}")
        self.jobs = jobs
        self.cancelled = False
        self._process_lock = threading.Lock()
        self._processes = set()
        self._places = threading.Semaphore(jobs)
        self._worker = threading.local()

    def submit(self, task):
        """Start ``task`` on a worker and return its future."""
        future = concurrent.futures.Future()
        threading.Thread(target=self._work, args=(task, future), daemon=True).start()
        return future

    def cancel(self):
        """Stop starting tasks (they raise CancelledError) and kill the
        processes from :meth:`run_process`."""
        with self._process_lock:
            self.cancelled = True
            for process in self._processes:
                _kill(process)

    def run_process(self, *args, **kwargs):
        """Run ``subprocess.Popen(*args, **kwargs)`` and return its exit code.

        The process gets its own group, so :meth:`cancel` kills its children too.
        """
        with self._process_lock:
            if self.cancelled:
                raise concurrent.futures.CancelledError()
            process = subprocess.Popen(*args, **kwargs, start_new_session=True)
            self._processes.add(process)
        try:
            return process.wait()
        finally:
            with self._process_lock:
                self._processes.discard(process)

    def _work(self, task, future):
        with self._places:
            self._worker.busy = True
            try:
                if self.cancelled:
                    raise concurrent.futures.CancelledError()
                future.set_result(task())
            except BaseException as error:
                future.set_exception(error)

    def wait(self, futures):
        """Wait for ``futures``. A task waiting lets another take its place."""
        busy = getattr(self._worker, "busy", False)
        if busy:
            self._places.release()
        try:
            concurrent.futures.wait(futures)
        except KeyboardInterrupt:
            self.cancel()
            raise
        finally:
            if busy:
                self._places.acquire()

    def run(self, tasks, in_order=False):
        """Run ``tasks`` at once, or in order, and return their results.

        All tasks run even if one raises; one error is raised as is, several
        as a group.
        """
        futures = []
        for task in tasks:
            futures.append(self.submit(task))
            if in_order:
                self.wait(futures[-1:])
        self.wait(futures)
        errors = [future.exception() for future in futures if future.exception() is not None]
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise BaseExceptionGroup("Several tasks failed", errors)
        return [future.result() for future in futures]


def _kill(process):
    """Kill ``process`` and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
