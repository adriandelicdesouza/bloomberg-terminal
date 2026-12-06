# NEWS: Headlines (M5)

Registered in M3 as `planned` (M5). Built in [#151](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/151).

## Chrome

- **Context:** `Markets`. **Function:** `News`.
- **Subtitle:** `HEADLINES · GDELT + RSS · {query or ALL}`.
- **Strip:** the quote strip when opened as `<TICKER> NEWS`, otherwise the portfolio strip.

## Commands

- `NEWS`: all headlines for the universe.
- `NEWS <query>`: a text search.
- `<TICKER> NEWS`: headlines for one security.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Headlines · {scope} ▾` | `Source: all / GDELT / RSS`, `Since: 24h / 7D / 30D` |

## Tables

**Headlines.** Rows 11–93, with `MORE`. Newest first.

| Label | API field | Format | Align | Click |
|---|---|---|---|---|
| Time | `published_at` | `MM/DD HH:MM` | left (label) | opens the article in a new tab (`rel="noopener noreferrer"`) |
| Headline | `title` | text (truncated to 100 characters; full text in the tooltip) | left | same |
| Source | `source_name` | text | right | — |
| Feed | `feed` (`GDELT`, `Yahoo RSS`, …) | text | right (muted) | — |
| Tickers | `tickers` | comma list | right | each ticker dispatches `<TICKER>` |

- Headlines are text only. The page shows no article bodies and no images.
- Attribution is shown as the source requires. GDELT needs a citation ([#95](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/95)).
- Google News RSS was dropped ([#206](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/206) R22), so it never appears here.

## Keys

`S` cycles the source filter. Hints: `NEWS <query> · <TICKER> NEWS · 11-93 open article`.

## API

`GET /api/news?q=&instrument=&source=&since=&limit=&cursor=` returns `{rows: NewsRow[], next, sources_status, as_of}`. The shape is proposed for the M5 news route; data comes from [#95](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/95).

## States

- **Refresh:** 5 min stale time and refetch.
- **Empty:** `No headlines for "<query>"`.
- **A feed down:** a Banner `GDELT unavailable: <reason>` (rate-limited, for example).

## Replaces

The vanilla News page (`/api/news`, `/api/news/search`).

## Wireframe

```text
[Markets] ◀ 94) Back  95) Export  96) Settings                                               [     News ]
HEADLINES · GDELT + RSS · ALL
┌Headlines · Universe ▾───────────────────────────────────────────────────────────────────────────────────┐
│Time          Headline                                                    Source       Feed       Tickers │
│11) 12/06 15:40 [headline text]                                           [outlet]     GDELT      AAPL    │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
