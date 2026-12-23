# Third-party notices

CoachMyData is licensed under the GNU AGPL v3.0 or later (see [LICENSE](LICENSE)).
It bundles, or shows to its users, the following work by others under their own
terms.

## garmin-givemydata

The `garmin-givemydata/` submodule, which syncs Garmin Connect into SQLite and
which the backend imports and runs:
[nrvim/garmin-givemydata](https://github.com/nrvim/garmin-givemydata) by Alex
(@nrvim), **GNU AGPL v3.0**. The submodule points at a public fork,
[cmcs/garmin-givemydata-upstream](https://github.com/cmcs/garmin-givemydata-upstream),
which adds one fix (retired gear) offered upstream as nrvim PR #106.

## Exercise pictures and names

`backend/exercise_library.json` lists exercise names, picture URLs and credits
from two libraries. Pictures are copied into the data folder when first shown and
are credited, with a link and their licence, under each picture in the app.

- [free-exercise-db](https://github.com/yuhonas/free-exercise-db) by yuhonas:
  **The Unlicense** (public domain). 873 exercises with start and end photos.
- [wger](https://wger.de/): one picture per exercise for 288 exercises, each
  under its own licence as wger gives it: **CC BY-SA 4.0** (244, of which 37
  are marked by wger as AI-generated), **CC BY-SA 3.0** (41) and **CC0** (3).
  The author is credited where wger names one (201 of the 288).

## Weather and elevation

- Weather: [Open-Meteo](https://open-meteo.com/), **CC BY 4.0**, credited in the
  activity view. Open-Meteo's free API is meant for non-commercial use.
- Terrain elevation: Open-Meteo's elevation API, built on the
  [Copernicus DEM GLO-90](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)
  (free licence). The app's climb and descent figures are derived from it:
  produced using Copernicus WorldDEM™-90 © DLR e.V. 2010-2014 and © Airbus
  Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European
  Union and ESA; all rights reserved.

## Maps

Activity routes are drawn on [OpenFreeMap](https://openfreemap.org/)'s Positron
style and tiles, built with [OpenMapTiles](https://openmaptiles.org/) from
[OpenStreetMap](https://www.openstreetmap.org/copyright) data
(© OpenStreetMap contributors, **ODbL**), with Natural Earth relief (public
domain). The credit shows on every map. The map is drawn with
[MapLibre GL JS](https://maplibre.org/) (**BSD-3-Clause**).

## Packages

- Frontend, shipped to the browser: React and react-dom (MIT), MapLibre GL JS
  (BSD-3-Clause), marked (MIT), and their dependencies, all MIT, ISC, BSD or
  Apache-2.0.
- Backend: Flask, SQLAlchemy, Alembic, the Anthropic and Google GenAI SDKs,
  garminconnect, SeleniumBase and others, listed in `backend/requirements.txt`
  and `garmin-givemydata/requirements.txt`. All are under permissive licences
  (MIT, BSD, Apache-2.0, PSF), apart from certifi, pathspec and some pytest
  plugins (MPL-2.0) and pynose (LGPL-2.1-or-later, pulled in by SeleniumBase),
  all of which are compatible with the AGPL.

Garmin and Garmin Connect are trademarks of Garmin Ltd. or its subsidiaries.
CoachMyData is not affiliated with or endorsed by Garmin.
