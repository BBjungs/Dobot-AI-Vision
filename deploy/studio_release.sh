#!/bin/bash
# Run from a terminal on Jetson as the account that owns the user service.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

controller=172.30.10.102
station_ip=172.30.10.101
unit=dobot-vision.service
status_url=http://127.0.0.1:8080/api/status
for dependency in systemctl ip curl ss; do
  command -v "$dependency" >/dev/null || { echo "Required command not installed: $dependency" >&2; exit 1; }
done
[[ -x /usr/bin/python3 ]] || { echo "Required interpreter not installed: /usr/bin/python3" >&2; exit 1; }
systemctl --user show "$unit" -p ActiveState -p MainPID -p UnitFileState
route=$(ip -j -4 route get "$controller") ||
  { echo "Could not query the controller route." >&2; exit 1; }
/usr/bin/python3 -c '
import json, sys
routes = json.load(sys.stdin)
if not any(route.get("prefsrc", route.get("src")) == sys.argv[1] for route in routes):
    sys.exit("The controller route does not originate from the station LAN address.")
' "$station_ip" <<< "$route"

source_sha=$(/usr/bin/python3 -B -c 'from dobot_vision.__main__ import source_version; print(source_version())')
echo "Source SHA-256: $source_sha"
if runtime=$(curl --noproxy '*' -fsS --max-time 4 "$status_url"); then
  runtime_sha=$(/usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["source_sha256"])' <<< "$runtime")
  echo "Runtime SHA-256 before deploy: $runtime_sha"
else
  command -v openssl >/dev/null || { echo "Required integration test command not installed: openssl" >&2; exit 1; }
  [[ -r /opt/ros/jazzy/setup.bash ]] || { echo "ROS Jazzy setup file is missing or unreadable." >&2; exit 1; }
  if systemctl --user is-active --quiet "$unit"; then
    echo "Active service status cannot be verified. Deployment cancelled." >&2
    exit 1
  fi
  runtime=
  runtime_sha=
fi

(
  set +u
  source /opt/ros/jazzy/setup.bash
  /usr/bin/python3 -B tests/dashboard_smoke.py
  /usr/bin/python3 -B -m pytest -o addopts='' -p no:cacheprovider tests
)

if [[ "$runtime_sha" == "$source_sha" ]]; then
  echo "Already on the latest source; no restart."
else
  verify_idle() {
    local current_status
    current_status=$(curl --noproxy '*' -fsS --max-time 4 "$status_url") || return 1
    /usr/bin/python3 -c '
import json, sys
s = json.load(sys.stdin)
if s.get("phase") != "IDLE" or s.get("motion_active") is not False or s.get("stop_unconfirmed"):
    sys.exit("Station has not reported IDLE with motion stopped. Deployment cancelled.")
if s.get("robot", {}).get("suction"):
    sys.exit("Suction is reported active. Deployment cancelled.")
' <<< "$current_status"
  }
  if [[ -n "$runtime" ]]; then verify_idle; fi
  read -r -p "Confirm the arm is stationary, the area is clear, the cup is empty, E-stop is ready, and the controller LAN IP is $controller. Type SAFE: " confirmation
  [[ "$confirmation" == SAFE ]] || { echo "Deployment cancelled."; exit 1; }

  umask 077
  backup=$(mktemp -d backups/jetson-deploy.XXXXXX)
  systemd_dir=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
  find dobot_vision deploy config tests -type f ! -path '*/__pycache__/*' -print0 |
    tar --null -T - -czf "$backup/workspace.tar.gz"
  if [[ -f "$systemd_dir/$unit" ]]; then cp -p "$systemd_dir/$unit" "$backup/"; fi
  if [[ -d "$systemd_dir/$unit.d" ]]; then cp -a "$systemd_dir/$unit.d" "$backup/"; fi
  printf '%s\n' "$source_sha" > "$backup/source-sha256"
  printf '%s\n' "${runtime_sha:-unavailable}" > "$backup/previous-runtime-sha256"
  (
    cd "$backup"
    find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
    sha256sum -c SHA256SUMS
  )
  echo "Backup: $backup"
  if [[ -n "$runtime" ]]; then verify_idle; fi
  /usr/bin/python3 -B -m deploy.lan_direct --station-safe --verified-lan-ip "$controller"
fi

systemctl --user status "$unit" --no-pager -l
systemctl --user is-enabled "$unit"
ss -ltnp '( sport = :8080 )'
runtime=$(curl --noproxy '*' -fsS --max-time 4 "$status_url")
/usr/bin/python3 -c '
import json,sys
s=json.load(sys.stdin)
if s.get("source_sha256") != sys.argv[1] or not s.get("access", {}).get("direct"):
    sys.exit("Runtime SHA or LAN Direct verification failed.")
if s.get("software_ready") is not True:
    sys.exit("Runtime did not report software readiness.")
print(json.dumps(s, indent=2, ensure_ascii=False))
' "$source_sha" <<< "$runtime"
printf 'Verify HTTP/no-login and the Guided Commissioning view from %s at http://%s:8080\n' "$controller" "$station_ip"
