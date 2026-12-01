"""Render a Class B validity-review sheet (HTML->PDF) from a generator manifest.

Usage:
  python make_validity_sheet.py --manifest out/<gen>/classB_manifest.json \
      --title "Card 2 (classical T5)" --out ~/Downloads/ClassB_Validity_<gen>.pdf
"""
import argparse
import html
import json
import subprocess

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    m = json.load(open(args.manifest))
    rew = [r for r in m if r["status"] == "reworded"]
    noop = [r for r in m if r["status"] != "reworded"]
    rows = ""
    for i, r in enumerate(rew, 1):
        rows += (f'<tr><td class="n">{i}</td><td>{r["trajectory_id"]}<br>'
                 f'<span class="c">{html.escape(r["root_cause_category"])}</span><br>'
                 f'step {r["root_cause_step"]}</td><td>{html.escape(r["original"])}</td>'
                 f'<td>{html.escape(r["reworded"])}</td>'
                 f'<td class="chk">meaning same?<br>error kept?<br>fluent?<br>'
                 f'□ keep □ drop</td></tr>\n')
    nolist = "".join(f'<li>{r["trajectory_id"]} (step {r["root_cause_step"]}, '
                     f'{html.escape(r["root_cause_category"])}, {r["status"]})</li>' for r in noop)
    doc = f'''<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(args.title)} validity</title><style>
@page{{size:Letter;margin:.5in .5in}}html{{font-size:9px}}body{{font-family:-apple-system,Arial,sans-serif;color:#111;line-height:1.3}}
h1{{font-size:1.45rem;margin:0 0 .1rem}}.sub{{color:#444;margin:0 0 .5rem}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #999;padding:.25rem .35rem;vertical-align:top;text-align:left}}
th{{background:#e9e9e9}}td.n{{text-align:center;font-weight:700}}.c{{color:#b42318;font-size:.85rem}}
.chk{{font-size:.8rem;white-space:nowrap;color:#333}}h2{{font-size:1.02rem;margin:.6rem 0 .2rem;border-bottom:1.5px solid #111}}
.note{{color:#444;font-size:.9rem}}</style></head><body>
<h1>{html.escape(args.title)} — Class B validity review</h1>
<p class="sub">Reviewer checks each reworded root-cause step kept the same meaning AND the same mistake, and is readable. Discard (don't relabel) any that changed meaning or are garbled.</p>
<p class="note">{len(rew)} reworded; {len(noop)} left unchanged (below). Only the root-cause step was altered in each variant; verified byte-identical elsewhere.</p>
<table><tr><th class="n">#</th><th>Trajectory</th><th>Original root-cause step</th><th>Reworded</th><th>Reviewer</th></tr>
{rows}</table>
<h2>Not reworded ({len(noop)})</h2><ul style="columns:3">{nolist}</ul>
</body></html>'''
    htmlpath = args.manifest.replace(".json", "_sheet.html")
    open(htmlpath, "w").write(doc)
    subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={args.out}", htmlpath], check=True,
                   stderr=subprocess.DEVNULL)
    print(f"{len(rew)} reworded, {len(noop)} unchanged -> {args.out}")


if __name__ == "__main__":
    main()
