"""Loads config.json (your own AP, device and map details; gitignored). See config.example.json."""
import json
import sys
from pathlib import Path

_path = Path(__file__).parent / "config.json"


def load():
    if not _path.exists():
        sys.exit("config.json not found: copy config.example.json to config.json and fill it in.")
    return json.load(open(_path, encoding="utf-8"))
