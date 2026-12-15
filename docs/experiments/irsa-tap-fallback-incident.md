# IRSA TAP discovery always fell back to DR1 cube tiles

Status: fix in progress on branch `local/irsa-tap-contains-fix` (uncommitted as of 2026-11-17).

## Symptom

Every region discovery ended on the DR1 All-Sky Cube fallback (S3 tiles)
instead of IRSA SPHEREx L2 products, even for regions IRSA covers. The
provider trace showed both IRSA TAP attempts failing with
`DeadlineExceeded: attempt took longer than 45 s` (or a `ReadTimeout`), then
`provider_fallback` (S3 index, empty) and the cube.

## Error trace

All references are to `apps/server/app/services/discovery.py` unless noted.

1. `resolve_region(...)` calls `query_irsa_tap(ra, dec, size)`.
2. `query_irsa_tap` builds the ADQL query (`spherex.artifact JOIN spherex.plane`)
   with the spatial filter `1 = INTERSECTS(BOX('ICRS', ra, dec, size, size), p.poly)`.
3. Each attempt gets a wall-clock budget of `TAP_ATTEMPT_DEADLINE_SECONDS = 45`
   and a per-request timeout of `TAP_QUERY_TIMEOUT = 30`
   (`apps/server/app/core/config.py`). The `remaining()` helper raises
   `DeadlineExceeded` once the budget is spent.
4. IRSA answers this spatial query in roughly 70-85 s per page (measurement
   recorded on 2026-11-17 in the config comment of the fix). The request
   therefore always ends in `httpx.ReadTimeout` (30 s) or `DeadlineExceeded`
   (45 s), never in a 200.
5. The exception is caught, and after `TAP_QUERY_RETRIES + 1 = 2` attempts the
   function returns `([], "ReadTimeout: ...")` or `([], "DeadlineExceeded: ...")`.
6. `resolve_region` classifies that warning with the `unavailable` regex
   (`ReadTimeout|...|DeadlineExceeded|...`), so it is treated as an outage
   and not as a client error.
7. Fallback chain: `query_index` (S3 L2 index) returns no products for the
   region, so `_try_cube_fallback` serves DR1 cube tiles.
8. `_remember_fallback` stores that result for `FALLBACK_REUSE_SECONDS = 600`.
   For the next 10 minutes `_recent_fallback` returns it directly
   (`provider_reuse` event) without retrying IRSA, so the failure also
   persisted after a single slow query.

The outcome was deterministic: no IRSA page could finish inside the budget,
so every discovery ended on the cube.

## Commits involved

| Commit | Author | Date | Change | Effect on the bug |
|---|---|---|---|---|
| `f504ebe` feat(server): expose discovery retry timing | dosquisd | 2026-11-14 19:49 -0500 | `TAP_QUERY_TIMEOUT` lowered from 60 s to 30 s. | Shrinks the per-request budget below what IRSA needs. |
| `0c60d4b` refactor(server): layer backend and remove local FITS support | dosquisd | 2026-11-15 09:27 -0500 | Moves the 30 s constant into `app/core/config.py`. | Carries the short timeout forward unchanged. |
| `295f6dd` feat(spherex): integrate large-field calibrated temporal jobs | dosquisd | 2026-11-15 14:48 -0500 | Replaces `CONTAINS(POINT(...), p.poly)` with `INTERSECTS(BOX(..., size, size), p.poly)` and adds paginated results (`TAP_PAGE_SIZE = 400`, cursor on `a.uri`). | **Root cause.** The box intersection is far slower on IRSA than a point containment, and pagination multiplies the slow pages within one attempt. |
| `e8f65a8` feat(spherex): fall back to DR1 All-Sky Cube tiles on S3 | AaronDLF | 2026-11-15 18:28 -0500 | Adds `_try_cube_fallback` after the empty S3 index. | Turns the TAP failure into a cube result instead of an error, which hid the root cause. |
| `0dde37d` feat(spherex): report live job progress and reuse fallback results | AaronDLF | 2026-11-15 19:13 -0500 | Adds `TAP_ATTEMPT_DEADLINE_SECONDS = 45`, `DeadlineExceeded` in the `unavailable` classifier, and the 600 s fallback reuse. | Caps the whole attempt (all pages) at 45 s and keeps serving the cube for 10 minutes without retrying IRSA. |

### Commit details

| Full hash | Author | Committer | Date | Scope |
|---|---|---|---|---|
| `f504ebe194de01c4793bf2cb48860e1ecea63914` | dosquisd | dosquisd | 2026-11-14 19:49 -0500 | 6 files, +252 / -18 |
| `0c60d4b728578eaa262e898767133257eaa67234` | dosquisd | dosquisd | 2026-11-15 09:27 -0500 | 85 files, +2439 / -1909 |
| `295f6dd8fe6308040db33a083ebe0cfeb4973c26` | dosquisd | dosquisd | 2026-11-15 14:48 -0500 | 23 files, +1275 / -131 |
| `e8f65a80836afea51fc48b083ac309c23c493692` | AaronDLF | AaronDLF | 2026-11-15 18:28 -0500 | 12 files, +1198 / -22 |
| `0dde37d119b80b3cf6cd9ff3da4de91398d2cda9` | AaronDLF | AaronDLF | 2026-11-15 19:13 -0500 | 8 files, +504 / -23 |

Data from `git show -s --format='%H|%an|%cn|%ad'` and `git show --shortstat`.

## Fix (uncommitted, `local/irsa-tap-contains-fix`)

- `discovery.py`: restore `1 = CONTAINS(POINT('ICRS', ra, dec), p.poly)`
  (the filter used before `295f6dd`).
- `config.py`: `TAP_QUERY_TIMEOUT` 30 → 120 s and
  `TAP_ATTEMPT_DEADLINE_SECONDS` 45 → 150 s, to fit the measured IRSA latency.
- `tests/test_expansion.py`: updated for the new query.

The same working tree also changes history mode (`jobs.py`, `EpochTimeline`,
`PlateWorkspace`, `test_temporal_jobs.py`). Those changes are unrelated to this
incident and should be committed separately.

## Lessons

- A timeout constant must follow measured upstream latency. Lowering it
  without a measurement turned a slow provider into a permanent fallback.
- A silent fallback needs a visible signal (log, metric, or UI notice of the
  TAP failure reason), or it hides regressions in the primary path.
- Reusing a fallback result for 600 s also reuses the failure; a forced
  refresh (`force_refresh`) is the only way to retry IRSA in that window.
