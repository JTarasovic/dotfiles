# Waybar custom/amdgpu: GPU busy % (text) and VRAM usage (tooltip).
#   in:  -n with --argjson busy/used/total, read from the card's sysfs
#   out: {text, tooltip, class}, class "warning" from 90% busy
# args: $busy $used $total

def gib: . / 1073741824 * 10 | round / 10;

{
  text: "󰢮 \($busy)%",
  tooltip: "VRAM \($used | gib)G / \($total | gib)G (\($used * 100 / $total | round)%)",
  class: (if $busy >= 90 then "warning" else "normal" end)
}
