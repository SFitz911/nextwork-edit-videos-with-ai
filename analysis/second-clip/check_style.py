"""Scratch check: every MEASURED node in the v1 backup is identical in the current style; rules load."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def measured(node, path=""):
    out = {}
    if isinstance(node, dict):
        if node.get("status") == "MEASURED":
            out[path] = json.dumps(node, sort_keys=True)
        for k, v in node.items():
            out.update(measured(v, f"{path}/{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out.update(measured(v, f"{path}[{i}]"))
    return out


v1 = json.loads((HERE / "live-shot-plain.v1.backup.json").read_text(encoding="utf-8"))
v2 = json.loads((ROOT / "styles" / "live-shot-plain.json").read_text(encoding="utf-8"))
m1, m2 = measured(v1), measured(v2)
print("MEASURED nodes v1:", len(m1), "v2:", len(m2), "identical:", m1 == m2)
print("version:", v2["version"])
for r in v2["rules"]:
    print(r["id"], sorted(r["parameters"]), "| feedback:", r["feedback"][:60])
