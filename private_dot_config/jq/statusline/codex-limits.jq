# CODEX_LIMITS: ChatGPT plan usage.
#   in:  the cached `.rate_limit` from ChatGPT's usage endpoint
#        ({primary_window, secondary_window}, each with `reset_at`), or a codex
#        session rollout event carrying `payload.rate_limits` ({primary,
#        secondary}, each with `resets_at`)
#   out: ⌬ 11%/19%   (5-hour/weekly)
import "term" as t;

# A snapshot taken before its window rolled over is stale: report 0%.
def pct: select(. != null)
  | (if (.reset_at // .resets_at // 0) > now then .used_percent else 0 end) as $p
  | "\($p | round)%" | t::by_pressure($p);

(.payload.rate_limits // .)
| [(.primary_window // .primary | pct), (.secondary_window // .secondary | pct)]
| select(length > 0)
| ("⌬" | t::dim) + " " + join("/" | t::dim)
