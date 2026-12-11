"""Parse-only checks of a file the seat just wrote, reported back in the tool result.

A model that rewrites a whole file can fix one line and break another; it should see that
at once, as Claude Code's post-edit diagnostics show it, rather than claim success. Nothing
here imports, runs or evaluates the file: Python is parsed to an AST only (no compile to
code), JSON and TOML are decoded. Other file types are not checked.
"""
import ast
import json
import tomllib


def check(path, data):
    """Return a short runtime-written verdict for `path`, or None if its type is not checked."""
    suffix = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    kind = {"py": "python", "json": "json", "toml": "toml"}.get(suffix)
    if kind is None:
        return None
    try:
        text = data.decode("utf-8")
        if kind == "python":
            ast.parse(text, filename=path)
        elif kind == "json":
            json.loads(text)
        else:
            tomllib.loads(text)
    except SyntaxError as exc:
        return f"python syntax error at line {exc.lineno}: {exc.msg}"
    except json.JSONDecodeError as exc:
        return f"json error at line {exc.lineno}, column {exc.colno}: {exc.msg}"
    except tomllib.TOMLDecodeError as exc:
        return f"toml error: {str(exc)[:160]}"
    except (UnicodeDecodeError, ValueError):
        return f"{kind} could not be parsed (bad bytes)"
    except (RecursionError, MemoryError):
        return f"{kind} not checked (too deeply nested)"
    return f"{kind} parses"
