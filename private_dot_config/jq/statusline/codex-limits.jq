# CODEX_LIMITS: ChatGPT plan usage from a codex session rollout.
#   in:  one rollout JSONL event carrying `payload.rate_limits`
#   out: ⌬ 11%/19%   (5-hour/weekly)
import "term" as t;

# A snapshot taken before its window rolled over is stale: report 0%.
def pct: select(. != null)
  | (if (.resets_at // 0) > now then .used_percent else 0 end) as $p
  | "\($p | round)%" | t::by_pressure($p);

.payload.rate_limits // {}
| [(.primary | pct), (.secondary | pct)]
| select(length > 0)
| ("⌬" | t::dim) + " " + join("/" | t::dim)
