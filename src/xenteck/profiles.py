"""Operator-configured provider profiles; no remote or dynamically imported plugins."""
import json
from pathlib import Path
import re

from .models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from .ollama import OllamaProvider

PROFILE = r"[a-z][a-z0-9_-]{0,31}"


def _event(raw):
    if not isinstance(raw, dict):
        raise ValueError("profile events must be objects")
    kind = raw.get("kind")
    if kind == "done" and set(raw) == {"kind"}:
        return ModelEvent(kind)
    if kind == "text" and set(raw) == {"kind","text"} and isinstance(raw["text"],str):
        return ModelEvent(kind,text=raw["text"])
    if kind == "tool" and set(raw) == {"kind","name","arguments"} and isinstance(raw["name"],str) and isinstance(raw["arguments"],dict):
        return ModelEvent(kind,call=ToolCall(raw["name"],raw["arguments"]))
    raise ValueError("invalid profile event")


def _provider(config, allow_local):
    if not isinstance(config,dict):
        raise ValueError("provider profile must be an object")
    if config.get("type") == "ollama" and allow_local and set(config) <= {"type","model","port"}:
        if not isinstance(config.get("model"),str) or type(config.get("port",11434)) is not int:
            raise ValueError("local profile requires an operator-supplied model label and numeric port")
        return OllamaProvider(config["model"],port=config.get("port",11434))
    return ScriptedProvider(_fixture_script(config))


def _fixture_script(config):
    if not isinstance(config, dict) or config.get("type") != "fixture" or set(config) != {"type", "turns"}:
        raise ValueError("provider profile is unsupported or live inference was not enabled")
    turns = config["turns"]
    if not isinstance(turns,list) or not 1 <= len(turns) <= 32:
        raise ValueError("fixture requires one to 32 turns")
    script={}
    for index, items in enumerate(turns):
        if not isinstance(items,list) or not 1 <= len(items) <= 16:
            raise ValueError("fixture requires one to 16 events per turn")
        events=tuple(_event(raw) for raw in items)
        if events[-1].kind != "done" or any(e.kind=="done" for e in events[:-1]):
            raise ValueError("each fixture turn needs one final done event")
        script[index]=events
    return script


def read_json(path, limit=256*1024):
    with Path(path).open("rb") as stream:
        data=stream.read(limit+1)
    if len(data)>limit:
        raise ValueError("operator configuration exceeds size limit")
    return json.loads(data)


def _profile_config(config):
    if not isinstance(config,dict) or not 1 <= len(config) <= 16 or any(not re.fullmatch(PROFILE,n) for n in config):
        raise ValueError("configure one to 16 valid named profiles")
    return config


def fixture_profile_names(config):
    """Validate simulated profile definitions without constructing providers."""
    config = _profile_config(config)
    for entry in config.values():
        _fixture_script(entry)
    return frozenset(config)


def load_profiles(path, *, allow_local=False):
    config = _profile_config(read_json(path))
    return ProviderRegistry({name:_provider(entry,allow_local) for name,entry in config.items()})
