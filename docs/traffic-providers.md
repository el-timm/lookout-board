# Traffic providers

Traffic incidents (crashes, closures, roadwork) come from a provider chosen
on the Traffic settings page. The worldwide ones, TomTom and HERE, are offered
everywhere; a regional one, such as NCDOT DriveNC for North Carolina, is
offered only where it covers the board's location, and `auto` picks a covering
regional feed when there is one (it knows its roads best), else TomTom. A
board that moves keeps a saved choice; the page just stops offering a regional
feed that no longer covers it.

## Adding one

One file in `board/traffic_providers/`, say `wsdot.py`, that defines a
`PROVIDER`:

```python
from board.traffic_providers.base import Provider, iso_epoch

def covers(lat, lon):
    return 45.5 <= lat <= 49.0 and -124.8 <= lon <= -116.9     # Washington, roughly

def fetch(session, lat, lon, radius_mi, key):
    r = session.get("https://.../incidents", params={"AccessCode": key}, timeout=20)
    r.raise_for_status()
    return [normalize(x) for x in r.json()]

PROVIDER = Provider(
    id="wsdot", name="WSDOT", region="Washington", covers=covers,
    link="https://wsdot.wa.gov/traffic/api/", poll_s=300, fetch=fetch,
    help="WSDOT lists Washington state highways; the free access code comes from wsdot.wa.gov/traffic/api.",
)
```

- `id` is the value saved as `sources.traffic.provider`; `name` is shown to
  people; `region` is `None` for a worldwide feed.
- `fetch` is given the board's `requests.Session`, the location, the radius
  in miles and the key, and returns a list of events in the DriveNC shape
  (below). Raise `requests` exceptions or `ValueError` on a bad answer: the
  source logs them, and rests an hour after a 401, 403 or 429.
- `source_text(ev)` is optional: the sheet's Source row, by default
  "`name` traffic, incident `ID`".
- Import only the standard library and `requests`. `board/config.py` reads
  this package at import time to list the choices, so a provider that
  imports `board.config` would make a cycle.
- The registry (`board/traffic_providers/__init__.py`) finds the file by
  itself; there is nothing to register.

## The event shape

Every provider normalizes into the fields DriveNC uses, since the tile and
its detail rows are written once for all feeds. The ones that matter:

| Field | Meaning |
| --- | --- |
| `ID` | unique per incident; the tile key |
| `RoadwayName`, `DirectionOfTravel` | the road and "Northbound", "Both Directions", or "" |
| `Description` | the sentence; "near X" or "between X and Y" in it gives the Where row |
| `Latitude`, `Longitude` | the point (the midpoint of a stretch) |
| `EventType` | `roadwork`, `closures` or `accidentsAndIncidents` |
| `EventSubType` | free text (`crash`, `disabledVehicle`, `laneClosure`, ...) matched by the condition table |
| `IsFullClosure`, `LanesAffected`, `Severity` | the warning tone and the detail line |
| `StartDate`, `Reported`, `LastUpdated`, `PlannedEndDate` | Unix seconds or `None`; `iso_epoch()` converts ISO strings |
| `Comment`, `County`, `Restrictions`, `DetourInstructions`, `Length` | extra rows when present |

`board/traffic_providers/tomtom.py` and `here.py` are the two worked
examples of normalizing a different API; `drivenc.py` is the native one.

## Testing

```bash
python -m board.sources.traffic          # one poll with config.yaml's provider and key, printed
python -m board.sources.traffic --sim    # plus the simulated crash
curl -X POST http://localhost:8080/simulate/traffic   # the crash tile on the running board
```
