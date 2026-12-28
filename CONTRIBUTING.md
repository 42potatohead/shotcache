# Contributing to ShotCache

ShotCache is an experimental local-first tool. The priority is correctness,
safe replay, reliable evidence, and maintainable adapters, not feature count.

- Open an issue before substantial additions; describe a real workflow and the problem.
- Keep one independently useful change per PR. Discuss a new adapter's API and
  execution policy before implementation.
- Reproduce bugs with a minimal fixture and add regression tests. Fixtures must
  not include API keys, private data, or copyrighted assets you cannot share.
- Run `python -m unittest discover -s tests -v` on an installed checkout.
  Tests may use local loopback HTTP mocks and FFmpeg, but never a paid service.
- Be truthful about skipped or untested platforms and AI assistance; disclose
  material assistance and personally understand, review and verify changes.
- Submit code under the repository's MIT license.

Useful early directions: manifest ergonomics, cache integrity, cross-platform
testing, real local media examples, and first-class adapters with predictable
execution and failure handling. No artificial engagement or automated PR volume.
