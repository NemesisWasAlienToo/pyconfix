# Parallel

Tasks that run side by side.

```sh
pyconfix --run RELEASE -j 4
```

`-j 4` runs up to 4 tasks at once. Without it, tasks run one at a time. Each line a task prints starts with its name.

To watch the tasks run, open the menu with the list view and run `RELEASE` or `BROKEN_RELEASE`:

```sh
pyconfix -j 4 --progress=list
```

Press `q` or Ctrl+C while it runs to cancel.

* `@&&` runs both sides at once
* `;&&` runs both sides in order, even if the first fails
* A task needed twice runs once: `FETCH` here

The scripts use `sleep`, so they need a POSIX shell.
