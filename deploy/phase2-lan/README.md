# LAN policy candidate • not installed

The active station.yaml web block already matches station-web.yaml. Keep it unchanged.
The service appends DOBOT_VISION_LAN_ALLOWLIST from config/dashboard.env.
90-restrict-lan.conf removes that variable from the unit environment. Check the launch scripts and effective process environment again at activation. Loopback and 172.30.10.102/32 retain control eligibility. No viewers have been identified. Add only approved individual /32 peers to viewer_allowlist.

Before activation, confirm the controller address, keep an independent administrative session open and review both Tailscale Serve routes to loopback on port 8080. A proxied connection may look local. Verify access restrictions at the proxy or tailnet before relying on this policy. No proxy, SSH or firewall changes are included here.

During an approved idle maintenance window, save the existing unit and configuration again. If the destination is absent, install only 90-restrict-lan.conf into ~/.config/systemd/user/dobot-vision.service.d/, reload the user manager and restart the unit. Inspect the backend environment, loaded networks and sessions from allowed and excluded clients, including the proxy. Recheck readback after reconnect.

Rollback by moving only the newly installed drop-in outside the unit directory, reloading the user manager and restarting in an idle maintenance window. Confirm original access and compare files against backups/phase2-20261218/rollback/. This restores the previous broad IPv4 exposure. Do not replace newer user edits.
