# Example Outputs

All files in this directory were generated directly by running `monorepo-impact-cli` against a real polyglot microservices monorepo (`microservices-platform`):

- [`sample-map.txt`](sample-map.txt) — `monorepo-impact-cli map ../microservices-platform`
- [`sample-impact.txt`](sample-impact.txt) — `monorepo-impact-cli analyze ../microservices-platform --base 6ed8e29~1 --head 6ed8e29`
- [`sample-impact.json`](sample-impact.json) — `monorepo-impact-cli analyze ../microservices-platform --base 27f556a~1 --head 27f556a --format json`
- [`sample-impact.md`](sample-impact.md) — `monorepo-impact-cli analyze ../microservices-platform --base 27f556a~1 --head 27f556a --format markdown`
- [`sample-release-notes.md`](sample-release-notes.md) — `monorepo-impact-cli analyze ../microservices-platform --base 27f556a~1 --head 27f556a --release-notes`
