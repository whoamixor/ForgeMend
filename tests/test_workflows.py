import glob
import inspect
import re
from pathlib import Path

import yaml

from services.apk_builder import ApkBuilderService

ROOT = Path(__file__).resolve().parent.parent


def load(path):
    d = yaml.safe_load((ROOT / path).read_text())
    d["on"] = d.get("on", d.get(True))  # PyYAML parses bare `on` as True
    return d


def test_all_workflows_parse():
    files = glob.glob(str(ROOT / ".github/workflows/*.yml")) + glob.glob(str(ROOT / "ci/*.yml"))
    assert len(files) >= 3
    for f in files:
        d = load(Path(f).relative_to(ROOT))
        assert d["jobs"] and d["on"], f


def test_ci_copy_in_sync():
    assert (ROOT / "ci/build-apk.yml").read_text() == (ROOT / ".github/workflows/build-apk.yml").read_text()


def test_dispatch_inputs_match_workflow():
    wf = load("ci/build-apk.yml")
    declared = wf["on"]["workflow_dispatch"]["inputs"]
    src = inspect.getsource(ApkBuilderService.dispatch)
    sent = set(re.findall(r'^\s+"(\w+)":', src, re.MULTILINE))
    assert sent == set(declared), (sent ^ set(declared))
    for name, spec in declared.items():
        if spec.get("required"):
            assert name in sent
    assert "build_id" in wf["run-name"]


def test_workflow_input_references_exist():
    text = (ROOT / "ci/build-apk.yml").read_text()
    declared = set(load("ci/build-apk.yml")["on"]["workflow_dispatch"]["inputs"])
    used = set(re.findall(r"inputs\.(\w+)", text))
    assert used <= declared, used - declared
    assert "apk-${{ inputs.build_id }}" in text  # artifact name the bot looks up


def test_main_yml_triggers_and_steps():
    wf = load(".github/workflows/main.yml")
    assert "push" in wf["on"] and "pull_request" in wf["on"]
    assert any("pytest" in s.get("run", "") for s in wf["jobs"]["test"]["steps"])


def test_procfile():
    assert (ROOT / "Procfile").read_text().strip() == "web: python bot.py"
