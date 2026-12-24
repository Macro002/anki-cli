# Changelog

## Unreleased

* Anki's own pages: `serve` now serves the Statistics screen, Deck Options (with FSRS
  optimize/simulate), Card Info and Congrats exactly as Anki Desktop shows them, under
  `[/profiles/<name>]/pages/`. The pages are taken from the `aqt` wheel matching the
  installed `anki` (downloaded once and checksum-verified, or `anki-cli pages install
  --wheel …` offline); no Qt needed.
* `anki-cli tui`: a full-screen terminal app (optional extra `ankicli[tui]`, built on
  Textual). It has a deck tree, a reviewer with audio and undo, a browser with preview,
  an add/edit note form, statistics with a review heatmap and due forecast, sync with
  login and the full-sync choice, and profiles. It works on a local collection or against
  a server.
* `scheduling.answer` accepts a learning card's prediction token until the card or the
  outcome of a rating changes. The token used to include the seconds since the last
  review, so it went stale within a second and such a card could not be answered.
* The CLI no longer crashes on consoles with a legacy code page (Windows cp1252).
* Automatic backups (`--backup-minutes`) create the backups folder: until a manual backup
  had made it, every automatic backup failed with "No such file or directory".
* The legacy `sync` action now fails when media sync fails or doesn't finish in time,
  like AnkiConnect, instead of returning success with media left unsynced.
* `serve` accepts a listening socket from systemd socket activation, and `--idle-exit
  SECONDS` (`ANKICLI_IDLE_EXIT`) exits after that long without a request, never during one.
* The first sync after logging in to AnkiWeb no longer fails with `HttpError { code: 400,
  context: "missing original size" }`. AnkiWeb assigns each account its own server in its
  first reply; `sync.run` remembered it but still sent the full sync and the media sync to
  AnkiWeb's main address, which refuses them. A full sync (`mode=upload`/`download`) or
  `sync.media` right after logging in now asks AnkiWeb for that server first.

## 0.1.0 — 2026-10-26

First release.

* AnkiConnect legacy protocol: all 122 actions, with AnkiConnect's parameter coercion,
  result shapes and error strings (verified with AnkiConnect's own test suite).
* AnkiConnect API v1 (JSON-RPC 2.0): all 95 methods, schema-conformant results,
  cursors, state tokens, batches, notifications and operations.
* 61 extension methods: sync (login, normal and full sync, media), backups and
  `.colpkg` restore/export, deck tree, filtered decks, Custom Study, FSRS optimizer and
  simulator, card info, bury/reposition, CSV import/export, empty cards, media check,
  undo/redo, config, preferences, profiles, headless reviewer, browser and editors.
* Multiple collections per server (`/profiles/<name>/`), one worker thread each.
* CLI: serve, call, decks, deck, add, find, show, study, import, export, sync, stats,
  check, backup, profiles, info.
* HTTP/1.1 keep-alive with TCP_NODELAY; media over `GET /media/<file>` with ranges.
* Docker image, systemd unit, CI on Linux/macOS/Windows.
