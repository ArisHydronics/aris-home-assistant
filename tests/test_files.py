"""Checks of the files Home Assistant reads, which nothing else here loads."""

import json
from pathlib import Path
import re
import tomllib
from typing import Any

import custom_components.aris as integration
from homeassistant.util.yaml import load_yaml_dict

ROOT = Path(__file__).parents[1]
FOLDER = Path(integration.__file__).parent


def _load(name: str) -> Any:
    return json.loads((FOLDER / name).read_text())


def test_versions_agree() -> None:
    """The manifest asks for the version of the library that is in this repo."""
    library = tomllib.loads((ROOT / "library/pyproject.toml").read_text())["project"]
    manifest = _load("manifest.json")
    assert manifest["requirements"] == [f"{library['name']}=={library['version']}"]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert manifest["version"] == project["version"]


def test_every_translation_key_exists() -> None:
    """Every error the code can raise has a message."""
    code = "".join(path.read_text() for path in FOLDER.glob("*.py"))
    exceptions = _load("translations/en.json")["exceptions"]
    raised = set(
        re.findall(r'translation_domain=DOMAIN,\s*translation_key="(\w+)"', code)
    )
    raised |= {"ignored", *(key for key in exceptions if key.startswith("ignored_"))}
    assert raised == set(exceptions)


def test_every_step_of_the_flow_has_text() -> None:
    """Every error, reason to stop and field in the config flow has a text."""
    code = (FOLDER / "config_flow.py").read_text()
    texts = _load("translations/en.json")["config"]
    errors = set(re.findall(r'rrors\[\S+\] = "(\w+)"', code))
    assert errors == set(texts["error"])
    # The other two are the reasons of helpers in Home Assistant.
    reasons = set(re.findall(r'reason="(\w+)"', code))
    assert reasons | {"already_configured", "unique_id_mismatch"} == set(texts["abort"])
    assert set(re.findall(r'step_id="(\w+)"', code)) == set(texts["step"])
    for step in texts["step"].values():
        assert step["data"].keys() == step["data_description"].keys()


def test_every_entity_has_a_name() -> None:
    """Icons are only given to entities that have a name."""
    names = _load("translations/en.json")["entity"]
    for platform, icons in _load("icons.json")["entity"].items():
        assert icons.keys() <= names[platform].keys()


def test_quality_scale() -> None:
    """Every rule is judged, and one that is not done says why."""
    rules = load_yaml_dict(str(FOLDER / "quality_scale.yaml"))["rules"]
    for name, status in rules.items():
        if status != "done":
            assert status["status"] in {"exempt", "todo"}, name
            assert status["comment"], name
