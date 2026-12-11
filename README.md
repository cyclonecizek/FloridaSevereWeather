# Florida Severe Weather Desk

A live, single-page severe weather dashboard for Florida: SPC outlooks, active watches and warnings,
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

## Settings you may want to change (all in `index.html`)

| What | Where |
|---|---|
| CARTO basemap key | `CARTO_KEY` |
| Brief locations | `SITES` (id, name, lat, lon) |
| Refresh intervals | the `setInterval` lines at the end of `init()` |

The CARTO key is visible to anyone who opens the page; that is normal for a map key on a static
site. If CARTO refuses the tiles, the map switches to OpenStreetMap by itself.

## Data sources

- SPC outlook polygons and mesoscale discussions: NOAA/NWS map services (SPC GeoJSON as backup)
- Warnings, watches, statements: api.weather.gov
- Radar tiles, storm reports, SPC discussion text: Iowa Environmental Mesonet
- Model point data and GEFS ensemble: Open-Meteo
- Graphics: SPC, CPC, CSU-MLP, Saint Louis University CIPS, NSF NCAR

Each feed has a status dot in the page header that turns red if it fails.

Leaflet 1.9.4 is bundled in `vendor/leaflet` (BSD 2-Clause). Fonts load from Google Fonts and fall
back to system fonts if blocked.

Not an official forecast product. Computed indices (STP, SCP, SHERBS3, helicity) are approximations
from point model data.
