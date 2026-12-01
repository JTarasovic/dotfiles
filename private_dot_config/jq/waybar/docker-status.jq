# Waybar custom/docker: container/image tallies for one docker daemon.
#   in:  `docker info --format '{{json .}}'`, with --arg sock SOCKET_PATH
#   out: {text, tooltip}
# args: $sock

def mode: if .SecurityOptions | any(test("rootless")) then "rootless" else "rootful" end;

{
  text: "󰡨 T:\(.Containers) R:\(.ContainersRunning) S:\(.ContainersStopped) P:\(.ContainersPaused) I:\(.Images)",
  tooltip: "\(mode) docker: \($sock)"
}
