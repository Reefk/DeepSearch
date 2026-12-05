# Python virtual environments

A virtual environment is an isolated folder with its own Python interpreter and installed packages. It keeps the dependencies of one project from breaking another.

## Creating one

```bash
python -m venv .venv
```

Activate it on Linux or macOS with `source .venv/bin/activate`, and on Windows with `.venv\Scripts\activate`.

## Why bother

- Two projects can need different versions of the same library.
- You can delete the folder and start over without touching the system Python.
- `pip freeze > requirements.txt` records exactly what the project uses.

## Common mistakes

1. Forgetting to activate the environment and installing packages globally.
2. Committing the `.venv` folder to git. Add it to `.gitignore` instead.
3. Moving the folder. Virtual environments contain absolute paths and break when moved, so recreate it instead.
