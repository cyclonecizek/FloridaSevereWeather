# East Central Florida Severe Weather Desk

A live, single-page severe weather dashboard for east central Florida (the NWS Melbourne forecast area): SPC outlooks, active watches and warnings,
radar, model severe-weather indices, and machine-learning guidance for short, medium and long range,
with a leadership brief view.

Static site: no build step, no server, no data files. Everything loads in the browser from public feeds.

## Deploy on GitHub Pages

1. Create a new repository (for example `FloridaSevereWeather`).
2. Upload everything in this folder, keeping the structure: `index.html`, `.nojekyll`, `README.md`
   and the `vendor/` folder. (`.nojekyll` is a hidden file; drag the whole folder contents into
   GitHub's "Add file > Upload files" page, or use `git add -A`.)
3. In the repository, open Settings > Pages. Under "Build and deployment", choose
   "Deploy from a branch", branch `main`, folder `/ (root)`, and save.
4. After a minute the site is live at `https://<your-username>.github.io/FloridaSevereWeather/`.

To update later, replace `index.html` and hard-refresh the page.

## Turn on the REFS pipeline

REFS is the one source the page cannot read directly, so a GitHub Actions job builds it.

1. Upload the `.github/`, `pipeline/` and `data/` folders along with everything else. `.github` is a
   hidden folder; `git add -A` picks it up, and GitHub's web uploader accepts it if you drag the folder.
2. In the repository, open Settings > Actions > General > Workflow permissions and choose
   "Read and write permissions". The job needs this to commit `data/refs.json`.
3. Open the Actions tab, pick "Update REFS", and click "Run workflow" for the first build. A full
   build downloads several GB of GRIB records and can take 15 to 40 minutes.
4. After that it runs every hour and exits in seconds unless a new REFS run (00, 06, 12, 18 UTC) is out.

If the REFS dot on the page stays red, open the latest "Update REFS" run log. To see exactly which
fields a member file holds, run `python pipeline/refs.py --inspect` locally or add it to the workflow.
Settings (members, levels, forecast hours, download roots) are at the top of `pipeline/refs.py`. The
locations come from `SITES` in `index.html`, so the two never disagree. GitHub pauses scheduled jobs
after 60 days without repository activity; the job's own commits count as activity.

## Settings you may want to change (all in `index.html`)

| What | Where |
|---|---|
| CARTO basemap key | `CARTO_KEY` |
| Brief locations | `SITES` (id, name, lat, lon) |
| Area outline and counties | `FL` (outline polygon) and `ECC` (county codes used to filter alerts) |
| Models on the model page | `MODELS` (Open-Meteo model ids, tried in order) |
| Radar products | `PRODS` |
| Refresh intervals | the `setInterval` lines at the end of `init()` |

The CARTO key is visible to anyone who opens the page; that is normal for a map key on a static
site. If CARTO refuses the tiles, the map switches to OpenStreetMap by itself.

## Data sources

- SPC outlook polygons and mesoscale discussions: NOAA/NWS map services (SPC GeoJSON as backup)
- Warnings, watches, statements: api.weather.gov
- MRMS base and composite reflectivity: NOAA/NCEP GeoServer (WMS)
- MRMS 1-hour rainfall, NEXRAD composite, storm reports, SPC discussion text: Iowa Environmental Mesonet
- Model point data: Open-Meteo, one model at a time (HRRR, RRFS, GFS, ECMWF, ICON), plus the GEFS ensemble
- REFS members: NOAA GRIB files (AWS open data, NOMADS as backup), decoded by `pipeline/refs.py` into `data/refs.json`
- Graphics: SPC, CPC, CSU-MLP, Saint Louis University CIPS, NSF NCAR

Each feed has a status dot in the page header that turns red if it fails.

Leaflet 1.9.4 is bundled in `vendor/leaflet` (BSD 2-Clause). Fonts load from Google Fonts and fall
back to system fonts if blocked.

Not an official forecast product. Computed indices (STP, SCP, SHERBS3, helicity) are approximations
from point model data.
