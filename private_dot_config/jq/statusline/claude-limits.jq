# CLAUDE_LIMITS: Claude plan usage windows from the statusline payload.
#   in:  Claude Code statusline JSON
#   out: 5h ██▒░░ 42% 1h29m 7d ███░░ 63%
#
# Only the 5-hour window gets a countdown; the weekly reset is always the same
# day, so it earns no space.
import "term" as t;

def window($label; $countdown): select(. != null)
  | .used_percentage as $pct
  | "\($label | t::dim) \("\($pct | t::gauge) \($pct | round)%" | t::by_pressure($pct))"
    + (if $countdown then .resets_at // 0 | t::countdown else "" end);

.rate_limits // {}
| [(.five_hour | window("5h"; true)), (.seven_day | window("7d"; false))]
| join(" ")
