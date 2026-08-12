# Data governance manifest（公开仓）

本清单记录**已进入公开仓库**的数据类文件的来源与敏感级别。  
完整真实会议转写仅允许存在于本地 `data/`（gitignore），不得入库。

| path | source | authorization | sensitivity | anonymization | purpose | retention |
|---|---|---|---|---|---|---|
| `fixtures/asr_snippet_inline.txt` | authored synthetic | project maintainers | public | n/a (synthetic) | CI / unit tests | keep while feature exists |
| `fixtures/asr_diarization_snippet.txt` | authored synthetic | project maintainers | public | n/a (synthetic) | CI / normalize tests | keep while feature exists |
| `mock_data/*` | authored synthetic eval fixtures | project maintainers | public | n/a (synthetic) | contract/fake/sentinel eval | keep |
| `evals/reference_packs/conference2.compare.json` | synthetic error-pattern pack (filename aliases local private set) | project maintainers | public | fully synthetic labels; no verbatim private transcript | Reference Pack schema + negative gates | keep |
| `evals/reference_packs/conference3.compare.json` | synthetic validation-pattern pack | project maintainers | public | fully synthetic labels; no verbatim private transcript | Reference Pack proposal/decision gates | keep |
| `data/README.md` | documentation only | project maintainers | public | n/a | explain local-only real data | keep |
| `data/*.txt`, `data/*.summary.md` | real meetings (local only) | **not authorized for public repo** | confidential | must not be committed | local pilot / private eval | local TTL set by operator |

## Rules

1. Do not commit real transcripts, summaries, or verbatim quotes from private meetings.
2. Reference Pack files in git are **pattern/gate catalogs**, not gold content from private summaries.
3. If a future public sample must derive from real meetings, add a new row here with explicit authorization, redaction method, and expiry before merging.
4. LLM debug dumps and default traces must not store prompt/response bodies (hash/count only).
