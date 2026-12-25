"""The results quoted in the README are those of the report, and its links exist."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_quoted_results():
    values = dict(
        re.findall(
            r"\\newcommand\{\\Val(\w+)\}\{([^}]*)\}",
            (ROOT / "docs/report/generated/values.tex").read_text(encoding="utf-8"),
        )
    )
    assert f"best bypass ratio is {values['QTwoBpr']} " in README
    assert f"further {values['GainNominalAbs']} % of fuel" in README
    bounds = f"between {values['GainWorstAbs']} and {values['GainLargestAbs']} %"
    assert bounds in README
    assert f"({values['StageOneWorst'].replace('-', '−')} %)" in README
    assert f"error of {values['AThreeTwoOneRms']} % in range" in README
    assert abs(float(values["StageTwoWorst"])) < 5.0
    assert float(values["OmdaoWorst"]) < 1e-8


def test_quoted_route_gain():
    path = ROOT / "results/q1_validation/decomposition_stage2.json"
    points = json.loads(path.read_text(encoding="utf-8"))["total_points"]
    assert f"saves {-points:.2f} % of trip fuel" in README


def test_links():
    targets = re.findall(r"\]\(([^)#]+)\)", README)
    assert targets
    for target in targets:
        assert (ROOT / target).exists(), target
