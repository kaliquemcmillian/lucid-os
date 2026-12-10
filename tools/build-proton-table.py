#!/usr/bin/env python3
"""Build Lucid's Proton table from ProtonDB player reports (https://www.protondb.com, data under ODbL).

For every Steam game, ranks the Proton versions players say work (newer reports count more)
and writes {appid: {"t": [best tool, next, ...], "n": works-reports, "nat": native share}}.

usage: build-proton-table.py reports_piiremoved.json out.json.gz
"""
import collections, gzip, json, math, re, sys, time

import ijson

HALF_LIFE = 365 * 86400          # a report a year old counts half
OLDEST = 4 * 365 * 86400         # ignore reports older than 4 years
NOW = time.time()


def tool_of(resp):
    v = resp.get("variant")
    if v == "experimental":
        return "proton_experimental"
    if v == "ge":
        c = (resp.get("customProtonVersion") or "").strip()
        m = re.match(r"^(?:Proton-)?GE-Proton(\d+)[-.](\d+)$", c)
        if m:
            return "GE-Proton%s-%s" % (m.group(1), m.group(2))
        return "ge-latest"
    if v == "official":
        p = (resp.get("protonVersion") or "").strip()
        if p in ("", "Default"):
            return "default"
        if p.lower().startswith("experimental"):
            return "proton_experimental"
        m = re.match(r"^(\d+)\.(\d+)", p)
        if m:
            major, minor = int(m.group(1)), int(m.group(2))
            if major >= 10:
                return "default"
            if major >= 7:
                return "proton_%d" % major
            if (major, minor) == (6, 3):
                return "proton_63"
            if (major, minor) == (5, 13):
                return "proton_513"
            if (major, minor) == (5, 0):
                return "proton_5"
        return None
    return None


def main(src, out):
    score = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0, 0]))  # app -> tool -> [w_yes, w_all, n_yes]
    native = collections.Counter()
    total = collections.Counter()
    with open(src, "rb") as f:
        for r in ijson.items(f, "item"):
            app = ((r.get("app") or {}).get("steam") or {}).get("appId")
            ts = r.get("timestamp") or 0
            if not app or NOW - ts > OLDEST:
                continue
            resp = r.get("responses") or {}
            total[app] += 1
            if resp.get("variant") == "native":
                native[app] += 1
                continue
            t = tool_of(resp)
            if not t:
                continue
            w = math.pow(0.5, max(0.0, NOW - ts) / HALF_LIFE)
            yes = resp.get("verdict") == "yes"
            s = score[app][t]
            s[1] += w
            if yes:
                s[0] += w
                s[2] += 1
    table = {}
    for app, tools in score.items():
        ranked = []
        for t, (wy, wa, ny) in tools.items():
            if ny == 0:
                continue
            ranked.append(((wy + 1) / (wa + 2), wy, t, ny))
        if not ranked:
            continue
        ranked.sort(reverse=True)
        table[app] = {"t": [t for _, _, t, _ in ranked[:5]], "n": sum(r[3] for r in ranked),
                      "nat": round(native[app] / total[app], 2) if total[app] else 0}
    with gzip.open(out, "wt") as f:
        json.dump({"source": "ProtonDB player reports (protondb.com), ODbL", "built": int(NOW), "games": table},
                  f, separators=(",", ":"))
    print("games:", len(table))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
