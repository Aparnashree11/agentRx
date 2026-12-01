#!/usr/bin/env python3
"""Redact PII from the Magentic-One baseline release before the held-out run.

Creates a redacted copy of a release (default v1.0.0 -> v1.0.1):
- Replaces every email and phone-like string with a stable [REDACTED_*] token
  (same real value -> same token across all files, even across formats).
- Redaction is applied within JSON string VALUES, so structure, step order, IDs
  and labels are unchanged.
- Writes a mirrored manifest.json with a `redaction` block and fresh SHA-256s.
- The token->original-value map CONTAINS the PII and is written to --audit-out
  (default ./redaction_audit_PII.json, which is gitignored). NEVER commit it.
- Verifies the output and refuses to finish if any email, formatted phone, or
  bare number in a phone-context field remains.

Usage:
    python scripts/redact_magentic.py            # v1.0.0 -> v1.0.1, audit to ./redaction_audit_PII.json
    python scripts/redact_magentic.py --src <dir> --dst <dir> --audit-out <path>
"""
import re, json, hashlib, argparse, sys
from pathlib import Path

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Formatted phone: area code + real separator + 3 + sep + 4, optional +1.
PHONE = re.compile(r"(?<![\w.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?![\d])")
# International / toll-free: a 3-4 digit group (e.g. 0800), then 3, then 3-4, with real
# separators. Requires separators so ISO dates (YYYY-MM-DD, day<3 digits) don't match.
PHONE_INTL = re.compile(r"(?<![\w.])\+?0?\d{3,4}[\s.\-]\d{3}[\s.\-]\d{3,4}(?![\d])")
# Bare phone in a phone-context field, e.g.  telephone":"2122288490  /  "faxNumber": "12122288490"
# Only the digit run after a phone-ish key is redacted, so order IDs (zpid, URL paths) are left alone.
PHONE_CTX = re.compile(
    r"(?i)(telephone|phonenumber|phone|tel|faxnumber|fax|mobile|cell)([\"'\s:=\\]{1,8})(\+?\d[\d\s().-]{5,}\d)")

# Verifier patterns (must all find zero in the output).
V_FORMATTED = PHONE
V_CTX_BARE = re.compile(
    r"(?i)(telephone|phonenumber|phone|tel|faxnumber|fax|mobile|cell)[\"'\s:=\\]{1,8}\d{7,}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data/benchmark_versions/magentic_one/baseline/v1.0.0")
    ap.add_argument("--dst", default="data/benchmark_versions/magentic_one/baseline/v1.0.1")
    ap.add_argument("--gt-name", default="magentic_one_ground_truth.json")
    ap.add_argument("--audit-out", default="redaction_audit_PII.json")
    args = ap.parse_args()
    SRC, DST = Path(args.src), Path(args.dst)
    AUDIT = Path(args.audit_out)

    email_map, phone_map = {}, {}
    counts = {"email_occ": 0, "phone_occ": 0}

    def phone_key(num):
        d = re.sub(r"\D", "", num)
        return d[-10:] if len(d) >= 10 else d

    def phone_token(key):
        if key not in phone_map:
            phone_map[key] = f"[REDACTED_PHONE_{len(phone_map)+1:03d}]"
        return phone_map[key]

    def tok_email(m):
        counts["email_occ"] += 1
        v = m.group(0)
        if v not in email_map:
            email_map[v] = f"[REDACTED_EMAIL_{len(email_map)+1:02d}]"
        return email_map[v]

    def tok_phone(m):
        counts["phone_occ"] += 1
        v = m.group(0)
        return v[:len(v) - len(v.lstrip())] + phone_token(phone_key(v))

    def tok_phone_ctx(m):
        counts["phone_occ"] += 1
        return m.group(1) + m.group(2) + phone_token(phone_key(m.group(3)))

    def redact_str(s):
        s = EMAIL.sub(tok_email, s)
        s = PHONE.sub(tok_phone, s)
        s = PHONE_INTL.sub(tok_phone, s)
        s = PHONE_CTX.sub(tok_phone_ctx, s)
        return s

    def redact(obj):
        if isinstance(obj, str):
            return redact_str(obj)
        if isinstance(obj, dict):
            return {k: redact(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [redact(v) for v in obj]
        return obj

    def sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    (DST / "trajectories").mkdir(parents=True, exist_ok=True)
    src_manifest = json.loads((SRC / "manifest.json").read_text())

    files_block = {}
    for f in sorted((SRC / "trajectories").glob("*.json")):
        out = redact(json.loads(f.read_text()))
        op = DST / "trajectories" / f.name
        op.write_text(json.dumps(out, ensure_ascii=False, indent=2))
        files_block[f.name] = {"sha256": sha(op),
                               "redacted_from": f"../v1.0.0/trajectories/{f.name}"}

    gt = json.loads((SRC / args.gt_name).read_text())
    (DST / args.gt_name).write_text(json.dumps(redact(gt), ensure_ascii=False, indent=2))

    manifest = {
        "manifest_schema_version": 1,
        "release": {"domain": "magentic_one", "variant": "baseline",
                    "version": DST.name, "parent_release": SRC.name},
        "source": "Redacted copy of the parent release. Only email and phone-like PII "
                  "replaced with stable [REDACTED_*] tokens inside string values; "
                  "structure, step order, IDs and labels unchanged.",
        "redaction": {
            "method": "regex substitution within JSON string values; each unique real "
                      "value -> one stable token (digits-only key for phones).",
            "patterns": {"email": EMAIL.pattern, "phone_formatted": PHONE.pattern,
                         "phone_context_bare": PHONE_CTX.pattern},
            "emails": {"unique": len(email_map), "occurrences": counts["email_occ"]},
            "phones": {"unique": len(phone_map), "occurrences": counts["phone_occ"]},
            "token_format": "[REDACTED_EMAIL_NN] / [REDACTED_PHONE_NNN]",
            "pii_value_map": "kept out of the repo (see --audit-out); never committed",
            "note": "Counts come from this scan; the earlier model-card figure "
                    "(10 emails / 188 phone-like) used a different, uncommitted pattern.",
        },
        "artifacts": {
            "trajectories": {"versioned_directory": f"magentic_one/baseline/{DST.name}/trajectories",
                             "records": len(files_block), "files": files_block},
            "annotations": {"path": f"magentic_one/baseline/{DST.name}/{args.gt_name}",
                            "sha256": sha(DST / args.gt_name),
                            "records": src_manifest["artifacts"]["annotations"]["records"],
                            "redacted_from": f"../v1.0.0/{args.gt_name}"},
        },
        "label_coverage": src_manifest["label_coverage"],
        "scope": src_manifest["scope"],
    }
    (DST / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    AUDIT.write_text(json.dumps({"emails": email_map, "phones": phone_map},
                                ensure_ascii=False, indent=2))

    # ---- verify ----
    # Broad residual detector: any run of >=3 digit groups joined by . - or space (catches
    # phone shapes we might have missed), minus ISO dates. Residuals are printed for review.
    BROAD = re.compile(r"(?<![\w.])\+?\d{2,4}(?:[\s.\-]\d{2,4}){2,4}(?![\d])")
    ISO_DATE = re.compile(r"^\d{4}[.\-]\d{2}[.\-]\d{2}$")
    res_email = res_fmt = res_ctx = 0
    broad_residuals = {}
    for f in list((DST / "trajectories").glob("*.json")) + [DST / args.gt_name]:
        t = f.read_text()
        res_email += len(EMAIL.findall(t))
        res_fmt += len(V_FORMATTED.findall(t)) + len(PHONE_INTL.findall(t))
        res_ctx += len(V_CTX_BARE.findall(t))
        for m in BROAD.findall(t):
            if not ISO_DATE.match(m.strip()):
                broad_residuals[m.strip()] = broad_residuals.get(m.strip(), 0) + 1

    print(f"REDACTED  emails: {len(email_map)} unique / {counts['email_occ']} occ   "
          f"phones: {len(phone_map)} unique / {counts['phone_occ']} occ")
    print(f"VERIFY  residual emails={res_email}  formatted-phones={res_fmt}  "
          f"phone-context bare={res_ctx}")
    if broad_residuals:
        print(f"BROAD residual grouped-number strings (review — expect non-phone IDs only): "
              f"{len(broad_residuals)} distinct")
        for s, n in sorted(broad_residuals.items(), key=lambda x: -x[1])[:15]:
            print(f"    {n:3}  {s}")
    print(f"PII value map (DO NOT COMMIT): {AUDIT}")
    if res_email == res_fmt == res_ctx == 0:
        print("CLEAN (strict email/phone/phone-context checks)")
    else:
        print("NOT CLEAN — residual PII found", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
