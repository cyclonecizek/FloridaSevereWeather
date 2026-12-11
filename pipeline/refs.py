#!/usr/bin/env python3
"""REFS member point data for the East Central Florida Severe Weather Desk.

Runs hourly in GitHub Actions. Finds the newest complete REFS cycle (00/06/12/18 UTC),
downloads only the GRIB records it needs from each ensemble member by byte range (using
each file's .idx inventory), reads the nearest grid point for every brief location in
index.html, and writes data/refs.json. The page computes shear, helicity, STP and the
other indices from this file exactly as it does for the other models.

If the newest complete cycle is already in data/refs.json the run exits without doing
anything, so most hourly runs take a few seconds.

  python pipeline/refs.py            normal run
  python pipeline/refs.py --inspect  print the inventory of one member file and exit
  python pipeline/refs.py --force    rebuild even if the cycle is already stored
"""
import argparse, concurrent.futures as cf, datetime as dt, json, math, os, re, sys, time

import numpy as np
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "refs.json")

# Where member files live. The first root that has the probe file is used for the run.
ROOTS = [
    "https://noaa-rrfs-ops-pds.s3.amazonaws.com",
    "https://nomads.ncep.noaa.gov/pub/data/nccf/com/refs/prod",
    "https://nomads.ncep.noaa.gov/pub/data/nccf/com/rrfs/prod",
]
PATH = "rrfsens.{ymd}/{cc}/{mem}/rrfs.t{cc}z.{mem}.{prod}nomads.3km.f{fh:03d}.conus.grib2"
MEMBERS = ["m001", "m002", "m003", "m004", "m005"]
LEVELS = [1000, 925, 850, 700, 500]                       # hPa; every level costs ~1 MB per file
FHOURS = list(range(1, 37)) + list(range(39, 61, 3))      # hourly to 36 h, 3-hourly to 60 h
LAST = 60
WORKERS = 4

# output key -> candidate (variable, level) pairs, first one found in the inventory wins
SURFACE = {
    "t2": [("TMP", "2 m above ground")],
    "d2": [("DPT", "2 m above ground")],
    "u10": [("UGRD", "10 m above ground")],
    "v10": [("VGRD", "10 m above ground")],
    "gust": [("GUST", "surface")],
    "cape": [("CAPE", "surface"), ("CAPE", "90-0 mb above ground"), ("CAPE", "180-0 mb above ground"),
             ("CAPE", "255-0 mb above ground")],
    "cin": [("CIN", "surface"), ("CIN", "90-0 mb above ground"), ("CIN", "180-0 mb above ground")],
    "uh": [("MXUPHL", "5000-2000 m above ground"), ("UPHL", "5000-2000 m above ground")],
    "refc": [("REFC", "entire atmosphere"), ("REFC", "entire atmosphere (considered as a single layer)")],
    "orog": [("HGT", "surface")],
}
WANT = dict(SURFACE)
for p in LEVELS:
    for k, v in (("u", "UGRD"), ("v", "VGRD"), ("z", "HGT"), ("t", "TMP")):
        WANT[f"{k}{p}"] = [(v, f"{p} mb")]

S = requests.Session()
S.headers["User-Agent"] = "ecfl-severe-weather-desk (github actions)"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def get(url, rng=None, tries=4):
    """GET with retries. Returns bytes, or None when the file is not there."""
    for i in range(tries):
        try:
            r = S.get(url, headers={"Range": f"bytes={rng}"} if rng else {}, timeout=90)
            if r.status_code in (403, 404, 416):
                return None
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if i == tries - 1:
                raise
            time.sleep(2 + 3 * i)


def exists(url):
    try:
        return S.head(url, timeout=20, allow_redirects=True).status_code == 200
    except requests.RequestException:
        return False


def read_sites():
    """The brief locations, read from index.html so the page and pipeline never disagree."""
    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    block = html[html.index("const SITES=["):]
    block = block[:block.index("];")]
    sites = [{"id": m[0], "lat": float(m[1]), "lon": float(m[2])}
             for m in re.findall(r"\{id:'(\w+)',name:'[^']*',lat:([-\d.]+),lon:([-\d.]+)\}", block)]
    if not sites:
        raise SystemExit("could not read SITES from index.html")
    return sites


def parse_idx(text):
    """[(var, level, start, end)] from a wgrib2 inventory; end is None for the last record."""
    rows = []
    for line in text.splitlines():
        f = line.split(":")
        if len(f) >= 6 and f[1].isdigit():
            rows.append([f[3], f[4], int(f[1]), None])
    for a, b in zip(rows, rows[1:]):
        a[3] = b[2] - 1 if b[2] > a[2] else None        # sub-messages share an offset
    return rows


def pick(rows, want):
    """{key: (start, end, 'VAR:level')} for the wanted keys this inventory has."""
    have = {}
    for var, lev, a, b in rows:
        have.setdefault((var, lev), (a, b))
    out = {}
    for key, cands in want.items():
        for c in cands:
            if c in have:
                out[key] = (*have[c], f"{c[0]}:{c[1]}")
                break
    return out


_grid = {}


def decode(msg, sites):
    """Values at the nearest grid point to each site, plus the wind rotation angle there."""
    import eccodes as ec
    gid = ec.codes_new_from_message(msg)
    try:
        gt = ec.codes_get(gid, "gridType")
        key = (gt, ec.codes_get(gid, "numberOfDataPoints"))
        if key not in _grid:
            lat = ec.codes_get_array(gid, "latitudes")
            lon = ec.codes_get_array(gid, "longitudes")
            lon = np.where(lon > 180, lon - 360, lon)
            idx, rot, dist = [], [], []
            n = lov = None
            if gt == "lambert":
                n = math.sin(math.radians(ec.codes_get(gid, "Latin1InDegrees")))
                lov = ec.codes_get(gid, "LoVInDegrees")
                lov = lov - 360 if lov > 180 else lov
            for s in sites:
                d2 = ((lat - s["lat"]) ** 2 + ((lon - s["lon"]) * math.cos(math.radians(s["lat"]))) ** 2)
                i = int(np.argmin(d2))
                idx.append(i)
                dist.append(math.sqrt(float(d2[i])) * 111.0)
                rot.append(n * math.radians(float(lon[i]) - lov) if n is not None else 0.0)
            grid_rel = bool(ec.codes_get(gid, "uvRelativeToGrid")) if ec.codes_is_defined(gid, "uvRelativeToGrid") else False
            _grid[key] = (np.array(idx), rot, dist, gt, grid_rel)
        idx, rot, dist, gt, grid_rel = _grid[key]
        vals = ec.codes_get_values(gid)[idx]
        miss = ec.codes_get(gid, "missingValue")
        return [None if (v == miss or not math.isfinite(v)) else float(v) for v in vals], rot, dist, gt, grid_rel
    finally:
        ec.codes_release(gid)


def fetch_file(base, ymd, cc, mem, fh, sites):
    """All wanted fields for one member and forecast hour: {key: [value per site]}."""
    out, meta = {}, {"used": {}}
    want = dict(WANT)
    for prod in ("prslev", "2dfld"):
        if not want:
            break
        url = base + "/" + PATH.format(ymd=ymd, cc=cc, mem=mem, prod=prod, fh=fh)
        idx = get(url + ".idx")
        if idx is None:
            continue
        sel = pick(parse_idx(idx.decode("ascii", "replace")), want)
        for key, (a, b, name) in sel.items():
            blob = get(url, f"{a}-{b}" if b is not None else f"{a}-")
            if not blob:
                continue
            try:
                vals, rot, dist, gt, grid_rel = decode(blob, sites)
            except Exception as e:                       # one bad record never sinks the file
                meta.setdefault("errors", []).append(f"{name}: {e}")
                continue
            out[key] = vals
            meta["used"][key] = name
            meta.update(rot=rot, dist=dist, grid=gt, grid_rel=grid_rel)
            want.pop(key, None)
    return mem, fh, out, meta


def to_page_fields(rec, meta, nsite):
    """One hour of one member in the field names the page's compute() reads."""
    rot = meta.get("rot") or [0.0] * nsite
    rotate = meta.get("grid_rel", False) and meta.get("grid") == "lambert"

    def wind(u, v, i):
        if u is None or v is None:
            return None, None
        if rotate:                                      # grid-relative -> earth-relative
            c, s = math.cos(rot[i]), math.sin(rot[i])
            u, v = u * c + v * s, -u * s + v * c
        return round(math.hypot(u, v), 1), round((270 - math.degrees(math.atan2(v, u))) % 360)

    g = lambda k, i: (rec.get(k) or [None] * nsite)[i]
    c2k = lambda x: None if x is None else round(x - 273.15, 1)
    r1 = lambda x, n=1: None if x is None else round(x, n)
    rows = []
    for i in range(nsite):
        s10, d10 = wind(g("u10", i), g("v10", i), i)
        row = {"temperature_2m": c2k(g("t2", i)), "dew_point_2m": c2k(g("d2", i)), "cape": r1(g("cape", i), 0),
               "convective_inhibition": r1(g("cin", i), 0), "wind_speed_10m": s10, "wind_direction_10m": d10,
               "wind_gusts_10m": r1(g("gust", i)), "updraft_helicity": r1(g("uh", i)), "reflectivity": r1(g("refc", i))}
        for p in LEVELS:
            sp, di = wind(g(f"u{p}", i), g(f"v{p}", i), i)
            row[f"wind_speed_{p}hPa"], row[f"wind_direction_{p}hPa"] = sp, di
            row[f"geopotential_height_{p}hPa"] = r1(g(f"z{p}", i), 0)
            row[f"temperature_{p}hPa"] = c2k(g(f"t{p}", i))
        rows.append((row, g("orog", i)))
    return rows


def newest_cycle(now):
    """(root, ymd, cc) of the newest cycle whose last forecast hour is published."""
    c = now.replace(minute=0, second=0, microsecond=0)
    c -= dt.timedelta(hours=c.hour % 6)
    for _ in range(6):
        ymd, cc = c.strftime("%Y%m%d"), c.strftime("%H")
        for base in ROOTS:
            if exists(base + "/" + PATH.format(ymd=ymd, cc=cc, mem=MEMBERS[0], prod="prslev", fh=LAST) + ".idx"):
                return base, ymd, cc, c
        c -= dt.timedelta(hours=6)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    sites = read_sites()
    found = newest_cycle(dt.datetime.now(dt.timezone.utc))
    if not found:
        log("no complete REFS cycle found under any root; leaving data/refs.json as it is")
        return 0
    base, ymd, cc, cyc = found
    cycle = cyc.strftime("%Y-%m-%dT%H:%MZ")
    log(f"newest complete cycle {cycle} at {base}")
    if a.inspect:
        for prod in ("prslev", "2dfld"):
            url = base + "/" + PATH.format(ymd=ymd, cc=cc, mem=MEMBERS[0], prod=prod, fh=1)
            idx = get(url + ".idx")
            print(f"\n== {url}\n" + (idx.decode("ascii", "replace") if idx else "(no inventory)"))
        return 0
    try:
        old = json.load(open(OUT))
    except Exception:
        old = {}
    if old.get("cycle") == cycle and old.get("members") and not a.force:
        log("this cycle is already stored; nothing to do")
        return 0

    tasks = [(m, fh) for m in MEMBERS for fh in FHOURS]
    res, metas, done = {}, {}, 0
    with cf.ProcessPoolExecutor(WORKERS) as ex:
        futs = [ex.submit(fetch_file, base, ymd, cc, m, fh, sites) for m, fh in tasks]
        for f in cf.as_completed(futs):
            try:
                mem, fh, out, meta = f.result()
            except Exception as e:
                log("file failed:", e)
                continue
            done += 1
            if out:
                res[(mem, fh)] = out
                metas[mem] = meta
            if done % 20 == 0:
                log(f"{done}/{len(tasks)} files")
    members = [m for m in MEMBERS if sum((m, fh) in res for fh in FHOURS) >= len(FHOURS) // 2]
    if not members:
        log("no member returned usable data; leaving data/refs.json as it is")
        return 1
    any_meta = metas[members[0]]
    times = [(cyc + dt.timedelta(hours=fh)).strftime("%Y-%m-%dT%H:%M") for fh in FHOURS]
    data = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "cycle": cycle,
            "source": base, "members": members, "time": times, "levels": LEVELS,
            "fields_used": any_meta.get("used", {}), "missing_fields": sorted(set(WANT) - set(any_meta.get("used", {}))),
            "grid": any_meta.get("grid"), "winds_rotated": bool(any_meta.get("grid_rel") and any_meta.get("grid") == "lambert"),
            "nearest_km": {s["id"]: round(d, 1) for s, d in zip(sites, any_meta.get("dist", []))}, "sites": {}}
    if any_meta.get("grid_rel") and any_meta.get("grid") != "lambert":
        data["warning"] = "winds are grid-relative on a non-Lambert grid and were not rotated; directions may be off"
    for si, s in enumerate(sites):
        site = {"elevation": None, "members": {}}
        for m in members:
            rows = []
            for fh in FHOURS:
                rec = res.get((m, fh))
                row, orog = to_page_fields(rec, metas[m], len(sites))[si] if rec else ({}, None)
                if orog is not None and site["elevation"] is None:
                    site["elevation"] = round(orog)
                rows.append(row)
            keys = sorted({k for r in rows for k in r})
            cols = {k: [r.get(k) for r in rows] for k in keys}       # a missing file leaves nulls for that hour
            site["members"][m] = {k: v for k, v in cols.items() if any(x is not None for x in v)}
        data["sites"][s["id"]] = site
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT + ".tmp", "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)
    log(f"wrote data/refs.json ({os.path.getsize(OUT) / 1024:.0f} kB): {len(members)} members, {len(FHOURS)} hours, "
        f"{len(sites)} locations; missing fields: {data['missing_fields'] or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
