# Cloak file format (version 2)

A `.locked` file is one encrypted stream. This page describes it exactly, so that the
files stay readable (by this program, a future one, or anyone's own tool) for as long as
you need them.

**Compatibility promise:** every released format version stays readable. A change that
alters any byte layout below gets a new `version` number; readers must reject versions
they do not know. `tests/test_golden.py` unlocks a committed v2 file on every test run.

All integers are big-endian.

## Header (44 bytes)

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 4 | magic | ASCII `CLOK` |
| 4 | 1 | version | `2` |
| 5 | 4 | `time_cost` | Argon2 passes (default 3) |
| 9 | 4 | `memory_kib` | Argon2 memory in KiB (default 65536 = 64 MiB) |
| 13 | 4 | `parallelism` | Argon2 lanes (default 4) |
| 17 | 16 | `salt` | random, new for every file |
| 33 | 7 | `nonce_prefix` | random, new for every file |
| 40 | 4 | `chunk_size` | plaintext bytes per chunk (default 1 048 576) |

The header is untrusted input. Readers reject: `time_cost` outside 1..20,
`parallelism` outside 1..16, `memory_kib` below `8 * parallelism` or above 1 048 576
(1 GiB), and `chunk_size` outside 1..67 108 864 (64 MiB).

## Key

```
key = Argon2id(
    password = NFKC-normalized(password) encoded as UTF-8,
    salt = header.salt, time_cost, memory_kib, parallelism from the header,
    output length = 32 bytes, Argon2 version 0x13 (19))
```

NFKC normalization means visually identical passwords (for example `é` typed as one
character or as `e` plus an accent) give the same key.

## Body

Directly after the header comes a sequence of sealed chunks:

```
sealed chunk = AES-256-GCM-encrypt(key, nonce, plaintext_chunk, aad = header) || 16-byte tag
nonce        = nonce_prefix (7) || chunk_index (4, starts at 0) || final_flag (1)
```

- Every chunk except the last holds exactly `chunk_size` plaintext bytes, so it is
  `chunk_size + 16` bytes on disk.
- The last chunk holds 1..`chunk_size` bytes (0 only for an empty stream), and is the
  only one whose `final_flag` is `0x01`; all others use `0x00`.
- The complete 44-byte header is the associated data of every chunk, so changing any
  header byte makes every chunk fail to authenticate.
- Chunk index and final flag in the nonce mean reordering, duplicating, dropping or
  appending chunks fails authentication. A file is only valid if the last chunk
  authenticates **with the final flag set** and nothing follows it.
- A wrong password and a damaged file are indistinguishable (both fail the first tag).

## Plaintext: a tar stream

The decrypted bytes are a POSIX **PAX** tar stream containing exactly one top-level
directory:

- the first entry is the top-level directory, named after the original folder;
- every other entry is a directory or a regular file, with a `/`-separated relative path
  that starts with the top-level name;
- no symlinks, hard links or devices are ever written, and readers refuse them;
- modification times are kept; owners, permissions beyond the basics, ACLs, alternate
  data streams and Windows attributes (hidden, read-only) are not.

Readers extract with Python's strict `tarfile` `data` filter, require exactly one
top-level entry, and must authenticate the whole file before accepting the result.

## Other

- File name: `<folder name>.locked`, or `locked-<8 hex digits>.locked` in anonymous mode
  (the real name is inside the encrypted tar either way).
- `<name>.locked.prev` is simply the previous `<name>.locked` (same format), kept when a
  `.locked` file is updated with `--replace` or an editing session.
- `src/cloak/cipher.py` contains an older in-memory format (also magic `CLOK`, version
  `1`). It is not used for folders and is not described here.
