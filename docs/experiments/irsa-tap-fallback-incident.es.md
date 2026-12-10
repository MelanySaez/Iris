# La consulta a IRSA TAP siempre terminaba en el fallback de cubos DR1

Estado: corrección en curso en la rama `local/irsa-tap-contains-fix` (sin commitear al 2026-11-17).

## Síntoma

Toda consulta de región terminaba en el fallback del DR1 All-Sky Cube
(tiles en S3) en lugar de devolver productos SPHEREx L2 de IRSA, incluso en
regiones que IRSA cubre. La traza del proveedor mostraba los dos intentos a
IRSA TAP fallando con `DeadlineExceeded: attempt took longer than 45 s` (o un
`ReadTimeout`), seguidos de `provider_fallback` (índice S3, vacío) y del cubo.

## Traza del error

Todas las referencias apuntan a `apps/server/app/services/discovery.py`, salvo que se indique otra cosa.

1. `resolve_region(...)` llama a `query_irsa_tap(ra, dec, size)`.
2. `query_irsa_tap` arma la consulta ADQL (`spherex.artifact JOIN spherex.plane`)
   con el filtro espacial `1 = INTERSECTS(BOX('ICRS', ra, dec, size, size), p.poly)`.
3. Cada intento tiene un presupuesto de tiempo total de
   `TAP_ATTEMPT_DEADLINE_SECONDS = 45` y un timeout por petición de
   `TAP_QUERY_TIMEOUT = 30` (`apps/server/app/core/config.py`). La función
   auxiliar `remaining()` lanza `DeadlineExceeded` cuando se agota el presupuesto.
4. IRSA responde esta consulta espacial en unos 70-85 s por página (medición
   registrada el 2026-11-17 en el comentario de config de la corrección). Por
   eso la petición siempre termina en `httpx.ReadTimeout` (30 s) o en
   `DeadlineExceeded` (45 s), nunca en un 200.
5. La excepción se captura y, tras `TAP_QUERY_RETRIES + 1 = 2` intentos, la
   función devuelve `([], "ReadTimeout: ...")` o `([], "DeadlineExceeded: ...")`.
6. `resolve_region` clasifica ese aviso con la regex `unavailable`
   (`ReadTimeout|...|DeadlineExceeded|...`), así que lo trata como una caída
   del servicio y no como un error del cliente.
7. Cadena de fallback: `query_index` (índice L2 en S3) no devuelve productos
   para la región, así que `_try_cube_fallback` sirve tiles del cubo DR1.
8. `_remember_fallback` guarda ese resultado durante `FALLBACK_REUSE_SECONDS = 600`.
   En los siguientes 10 minutos `_recent_fallback` lo devuelve directamente
   (evento `provider_reuse`) sin volver a consultar IRSA, de modo que una sola
   consulta lenta dejaba el fallo fijado.

El resultado era determinista: ninguna página de IRSA podía terminar dentro
del presupuesto, así que toda consulta acababa en el cubo.

## Commits involucrados

| Commit | Autor | Fecha | Cambio | Efecto en el bug |
|---|---|---|---|---|
| `f504ebe` feat(server): expose discovery retry timing | dosquisd | 2026-11-14 19:49 -0500 | Baja `TAP_QUERY_TIMEOUT` de 60 s a 30 s. | Deja el presupuesto por petición por debajo de lo que IRSA necesita. |
| `0c60d4b` refactor(server): layer backend and remove local FITS support | dosquisd | 2026-11-15 09:27 -0500 | Mueve la constante de 30 s a `app/core/config.py`. | Arrastra el timeout corto sin cambios. |
| `295f6dd` feat(spherex): integrate large-field calibrated temporal jobs | dosquisd | 2026-11-15 14:48 -0500 | Reemplaza `CONTAINS(POINT(...), p.poly)` por `INTERSECTS(BOX(..., size, size), p.poly)` y agrega paginación (`TAP_PAGE_SIZE = 400`, cursor sobre `a.uri`). | **Causa raíz.** La intersección con una caja es mucho más lenta en IRSA que comprobar si un punto está contenido, y la paginación multiplica las páginas lentas dentro de un mismo intento. |
| `e8f65a8` feat(spherex): fall back to DR1 All-Sky Cube tiles on S3 | AaronDLF | 2026-11-15 18:28 -0500 | Agrega `_try_cube_fallback` cuando el índice S3 viene vacío. | Convierte el fallo de TAP en un resultado del cubo en vez de un error, lo que ocultó la causa raíz. |
| `0dde37d` feat(spherex): report live job progress and reuse fallback results | AaronDLF | 2026-11-15 19:13 -0500 | Agrega `TAP_ATTEMPT_DEADLINE_SECONDS = 45`, `DeadlineExceeded` en el clasificador `unavailable` y la reutilización del fallback durante 600 s. | Limita el intento completo (todas las páginas) a 45 s y sigue sirviendo el cubo durante 10 minutos sin reintentar IRSA. |

### Detalle de commits

| Hash completo | Autor | Commit hecho por | Fecha | Alcance |
|---|---|---|---|---|
| `f504ebe194de01c4793bf2cb48860e1ecea63914` | dosquisd | dosquisd | 2026-11-14 19:49 -0500 | 6 archivos, +252 / -18 |
| `0c60d4b728578eaa262e898767133257eaa67234` | dosquisd | dosquisd | 2026-11-15 09:27 -0500 | 85 archivos, +2439 / -1909 |
| `295f6dd8fe6308040db33a083ebe0cfeb4973c26` | dosquisd | dosquisd | 2026-11-15 14:48 -0500 | 23 archivos, +1275 / -131 |
| `e8f65a80836afea51fc48b083ac309c23c493692` | AaronDLF | AaronDLF | 2026-11-15 18:28 -0500 | 12 archivos, +1198 / -22 |
| `0dde37d119b80b3cf6cd9ff3da4de91398d2cda9` | AaronDLF | AaronDLF | 2026-11-15 19:13 -0500 | 8 archivos, +504 / -23 |

Datos obtenidos con `git show -s --format='%H|%an|%cn|%ad'` y `git show --shortstat`.

## Corrección (sin commitear, `local/irsa-tap-contains-fix`)

- `discovery.py`: restaura `1 = CONTAINS(POINT('ICRS', ra, dec), p.poly)`
  (el filtro usado antes de `295f6dd`).
- `config.py`: `TAP_QUERY_TIMEOUT` de 30 a 120 s y
  `TAP_ATTEMPT_DEADLINE_SECONDS` de 45 a 150 s, para ajustarse a la latencia
  medida de IRSA.
- `tests/test_expansion.py`: actualizado para la nueva consulta.

El mismo árbol de trabajo también cambia el modo historial (`jobs.py`,
`EpochTimeline`, `PlateWorkspace`, `test_temporal_jobs.py`). Esos cambios no
tienen relación con este incidente y conviene commitearlos por separado.

## Lecciones

- Un timeout debe basarse en la latencia medida del servicio externo.
  Bajarlo sin medir convirtió un proveedor lento en un fallback permanente.
- Un fallback silencioso necesita una señal visible (log, métrica o aviso en
  la UI con el motivo del fallo de TAP); si no, oculta regresiones en el
  camino principal.
- Reutilizar un resultado de fallback durante 600 s también reutiliza el
  fallo; un refresco forzado (`force_refresh`) es la única forma de volver a
  consultar IRSA en esa ventana.
