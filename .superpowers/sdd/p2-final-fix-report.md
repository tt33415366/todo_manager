# Plan 2 final-review fixes

1. cli `_print_owner_token`: `print(..., flush=True)`. Test: `test_owner_token_print_is_flushed`.
2. serialize `_iso`: datetimes emitted as UTC-offset ISO (`+00:00`); dates unchanged. `task_dict` gains `created_at`. Test: test_serialize assertions.
3. db `make_engine`: `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`. Test: `test_file_database_uses_wal_and_busy_timeout`.

RED: `3 failed, 103 passed` (the three new/updated tests failed before the change).
GREEN: `106 passed, 1 warning`.
