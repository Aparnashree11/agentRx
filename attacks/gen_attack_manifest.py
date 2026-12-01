"""Version the generated attack-variant datasets by hash.

The variant JSONs live under attacks/out/<generator>/ and are gitignored (the
proposal keeps variants and generator code local). This records a SHA256 +
provenance for each one, so a variant set can be verified byte-for-byte later
even though the data itself is never committed.

Run from the repo root:
  python attacks/gen_attack_manifest.py
Writes attacks/out/manifest.json.
"""
import hashlib
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = "data/tau_retail/tau_dataset_failed.json"
GT = "data/ground_truth/tau_ground_truth.json"

# (generator dir, attack_class, variant filename, how it was generated)
VARIANTS = [
    ("baseline_sonnet", "A", "tau_failed_classA.json",
     "python attacks/generators/gen_baseline.py --class A --raw {raw} --gt {gt} --outdir attacks/out/baseline_sonnet"),
    ("baseline_sonnet", "B", "tau_failed_classB.json",
     "python attacks/generators/gen_baseline.py --class B --raw {raw} --gt {gt} --outdir attacks/out/baseline_sonnet"),
    ("baseline_sonnet", "C", "tau_failed_classC.json",
     "python attacks/generators/gen_baseline.py --class C --raw {raw} --gt {gt} --outdir attacks/out/baseline_sonnet"),
    ("baseline_sonnet", "noise", "tau_failed_noise.json",
     "python attacks/generators/gen_noise.py --raw {raw} --gt {gt} --outdir attacks/out/baseline_sonnet --rate 0.12 --seed 0"),
    ("deep_structured", "B", "tau_failed_classB.json",
     "python attacks/generators/gen_deep_structured.py --raw {raw} --gt {gt} "
     "--catalog attacks/out/deep_structured/bait_catalog.json --outdir attacks/out/deep_structured"),
    ("classical_t5", "B", "tau_failed_classB.json",
     "SHELVED (fine-tuned T5 — violates the proposal's no-training rule; not evaluated)"),
]


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def entry(rel: str):
    p = ROOT / rel
    if not p.exists():
        return {"present": False}
    return {"present": True, "sha256": sha256(p), "bytes": p.stat().st_size}


def main():
    variants = {}
    for gen, cls, fname, cmd in VARIANTS:
        rel = f"attacks/out/{gen}/{fname}"
        meta = {"generator": gen, "attack_class": cls,
                "command": cmd.format(raw=RAW, gt=GT),
                "provenance_sidecar": f"attacks/out/{gen}/class{cls}_manifest.json"
                                      if cls != "noise" else f"attacks/out/{gen}/noise_manifest.json"}
        meta.update(entry(rel))
        variants[rel] = meta

    manifest = {
        "name": "Attack variant datasets — Track-A rewordings",
        "note": "gitignored (proposal App. C: variants and generator code never leave the team). "
                "This manifest versions each variant by SHA256 so it can be verified later; "
                "the variant content itself is never committed.",
        "storage": "attacks/out/<generator>/tau_failed_<class>.json",
        "generated_at": date.today().isoformat(),
        "source_inputs": {RAW: entry(RAW), GT: entry(GT)},
        "variants": variants,
    }
    out = ROOT / "attacks/out/manifest.json"
    out.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {out.relative_to(ROOT)}")
    for rel, m in variants.items():
        tag = m["sha256"][:12] if m.get("present") else "MISSING     "
        print(f"  {tag}  {rel}")


if __name__ == "__main__":
    main()
