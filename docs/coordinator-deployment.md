# Deploy a public seed Coordinator (v0.9.1)

This is an operator runbook for one small, low-cost Linux VPS with a persistent disk and a DNS name. It deliberately uses the Coordinator's built-in TLS listener instead of an HTTP reverse proxy: the Coordinator uses the socket peer address for IP-group admission and registration limits, so a generic proxy would make every client appear to come from the proxy address unless trusted-proxy support is added. This service is experimental; one VPS is a single point of failure, not a production SLA.

## 1. Choose and prepare a host

A small Ubuntu/Debian VM (for example, 1–2 vCPU, 1–2 GB RAM, and 10+ GB persistent disk) can host the Python service. Compare provider current free-tier limits, traffic caps, persistent-volume policy, outbound restrictions and backup charges before relying on a free tier; provider plans change. A free ephemeral/sleeping host is unsuitable for a seed Coordinator. Use a dedicated unprivileged `vai` account, SSH keys, automatic security updates, and a domain such as `coord.example.net` whose A/AAAA records point directly to this server.

Open only SSH, HTTP for certificate issuance/renewal, and the chosen Coordinator TLS port (examples below use 8443). Do not expose the Python process over plaintext HTTP. Do not run the development faucet or demo startup scripts.

```sh
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git certbot ufw
sudo adduser --system --group --home /var/lib/vai vai
sudo install -d -o root -g root -m 0755 /opt/ventilatingai
sudo install -d -o root -g vai -m 0750 /etc/vai/tls
sudo install -d -o vai -g vai -m 0750 /var/lib/vai
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 8443/tcp
sudo ufw enable
```

Configure DNS before requesting a certificate. Obtain a publicly trusted certificate using the host's supported ACME client. A standalone Certbot example (temporarily uses TCP/80) is:

```sh
sudo certbot certonly --standalone -d coord.example.net
```

Copy the initial files into the service-readable directory (replace the lineage path if Certbot used a different name):

```sh
sudo install -o root -g vai -m 0640 /etc/letsencrypt/live/coord.example.net/fullchain.pem /etc/vai/tls/fullchain.pem
sudo install -o root -g vai -m 0640 /etc/letsencrypt/live/coord.example.net/privkey.pem /etc/vai/tls/privkey.pem
```

Keep `/etc/vai/tls` directory mode `0750`; never make the private key world-readable. After creating the systemd unit in step 3, install a root-owned deploy hook to refresh the copies and restart the service:

```sh
sudo tee /usr/local/sbin/vai-cert-deploy.sh >/dev/null <<'EOF'
#!/bin/sh
set -eu
install -d -o root -g vai -m 0750 /etc/vai/tls
install -o root -g vai -m 0640 "$RENEWED_LINEAGE/fullchain.pem" /etc/vai/tls/fullchain.pem
install -o root -g vai -m 0640 "$RENEWED_LINEAGE/privkey.pem" /etc/vai/tls/privkey.pem
systemctl restart vai-coordinator.service
EOF
sudo chmod 0750 /usr/local/sbin/vai-cert-deploy.sh
sudo ln -s /usr/local/sbin/vai-cert-deploy.sh /etc/letsencrypt/renewal-hooks/deploy/vai-coordinator
```

Test renewal with the ACME client's staging/dry-run option before relying on it. The service below reads these copied files on startup.

## 2. Install the application and generate the stable Coordinator identity

Use a reviewed release/tag (rather than an unpinned development checkout) and record its commit. Keep source under `/opt/ventilatingai`, with writable state only under `/var/lib/vai`.

```sh
sudo git clone --branch v0.9.1 --depth 1 https://github.com/Limkco/VentilatingAi.git /opt/ventilatingai
sudo python3 -m venv /var/lib/vai/venv
sudo chown -R vai:vai /var/lib/vai
sudo -u vai /var/lib/vai/venv/bin/python -m pip install --upgrade pip
sudo -u vai /var/lib/vai/venv/bin/python -m pip install /opt/ventilatingai
sudo -u vai mkdir -p /var/lib/vai/keys
```

Create (or read) the persistent Federation key and print the fingerprint to publish through an independent trusted channel:

```sh
sudo -u vai env PYTHONPATH=/opt/ventilatingai/src /var/lib/vai/venv/bin/python -m ventilating_ai.coordinator \
  --coordinator-id coord-example --db /var/lib/vai/coordinator.sqlite3 \
  --data-dir /var/lib/vai/keys --show-federation-fingerprint
```

Store the resulting coordinator ID and SHA-256 fingerprint in the operator's inventory. Back up `/var/lib/vai/keys` securely: changing/loss of this key changes the Coordinator identity and invalidates existing pins. For a single Coordinator, no peer file or shared admission-group key is needed. For a federation, provision a peer file with the exact pinned peer URL, ID and fingerprint, and securely distribute one random 32-byte-or-longer admission-group key to all peers through a separate channel. Never put that group key in a public repository or a public seed file.

## 3. Run under systemd with direct TLS

Create `/etc/systemd/system/vai-coordinator.service`, substituting the DNS name, stable ID and paths. `VAI_ALLOW_DEV_FAUCET=0` is explicit and must remain so.

```ini
[Unit]
Description=VentilatingAI seed Coordinator
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=vai
Group=vai
WorkingDirectory=/opt/ventilatingai
Environment=PYTHONPATH=/opt/ventilatingai/src
Environment=VAI_ALLOW_DEV_FAUCET=0
ExecStart=/var/lib/vai/venv/bin/python -m ventilating_ai.coordinator --host 0.0.0.0 --port 8443 --coordinator-id coord-example --public-url https://coord.example.net:8443 --db /var/lib/vai/coordinator.sqlite3 --data-dir /var/lib/vai/keys --tls-cert /etc/vai/tls/fullchain.pem --tls-key /etc/vai/tls/privkey.pem --audit-probability 1.0
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/vai

[Install]
WantedBy=multi-user.target
```

If using federation, add `--peers-file /etc/vai/peers.txt --admission-group-key-file /etc/vai/admission-group.key` and ensure these paths are readable only by root/the service group. Restrict the firewall so only intended Coordinator peers can access administrative or peer-only connectivity; federation API requests are signature-pinned but should still use TLS. Do not enable `--allow-shared-ip-demo`, `--allow-simulated-attestation` or `--allow-dev-faucet` on a public host.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now vai-coordinator
sudo systemctl status vai-coordinator
curl --fail --show-error https://coord.example.net:8443/health
curl --fail --show-error https://coord.example.net:8443/v1/network/health
```

The health endpoint should report `ok`. Publish a seed line only after independently verifying the fingerprint:

```text
https://coord.example.net:8443 coord-example sha256:<64-hex-fingerprint>
```

Clients and workers should connect using this HTTPS URL and a separately received pinned seed file. If using a private CA, install and provide its CA certificate to clients/workers. Never teach users to disable TLS verification or trust a key learned from the same untrusted connection.

## 4. Backups and recovery

A backup must include the SQLite database, Coordinator/Federation and ledger keys, peer configuration, admission-group key (if federation is enabled), and TLS/private-key recovery material. Protect backups with encryption and access controls at least as strong as the live server. Do not put backups in a public bucket or in this Git repository. Define retention and deletion times appropriate to your jurisdiction and threat model.

The simplest consistent backup is to stop the single service, archive state/config, then restart. This creates a brief outage and avoids copying an active SQLite WAL inconsistently:

```sh
sudo systemctl stop vai-coordinator
sudo tar --xattrs --acls -C / -czf /secure-backup/vai-$(date -u +%Y%m%dT%H%M%SZ).tar.gz \
  var/lib/vai etc/vai etc/systemd/system/vai-coordinator.service
sudo systemctl start vai-coordinator
```

Encrypt and move the archive off-host; verify its checksum and keep a separately protected copy of recovery instructions. Periodically restore into an isolated staging VM with networking/firewall blocked, start the service against the restored DB/keys, verify balances, ledger and fingerprint, and then destroy the staging copy securely. A database-only backup without identity keys is not a complete recovery.

## 5. Monitoring and operations

- Check `systemctl is-active vai-coordinator`, `systemctl status`, and `journalctl -u vai-coordinator --since '15 minutes ago'`. Keep logs access-controlled; never paste signed requests, seed/private keys, prompts, or task results into tickets.
- Probe `/health` over HTTPS every 1–5 minutes from an external monitor and alert on TLS expiry, repeated failures, disk pressure, service restarts and failed backups. `GET /v1/network/health` is an anonymous aggregate (cached online-node count and 24-hour task metrics for this Coordinator, not global consensus); it is suitable for a simple public status page but is not a settlement audit.
- Watch filesystem space and inodes for `/var/lib/vai`; SQLite WAL and backups grow. Use an alert before the disk is nearly full. Do not put SQLite on an unreliable network filesystem.
- Check `certbot renew --dry-run` and test the deploy hook. Confirm the service restarts and HTTPS health returns after renewal.
- Keep the OS, Python dependencies and application release patched. Apply upgrades during a maintenance window; back up first. Do not overwrite or regenerate the Coordinator key on upgrade.
- A small single server has no automatic failover. A server outage can stop new task admission and delay completions; escrow is refunded after task deadline when the Coordinator recovers and processes the timeout. There is no replicated global consensus or automatic state migration in this release.

## 6. Production cautions

The software remains an experimental MVP. TLS protects transport but does not make a Coordinator operator trustworthy; the Coordinator holds metadata and local point/task state. `worker-visible` tasks reveal input to executing Workers. Confidential/TEE execution is not implemented. Point balances are internal non-transferable units, not cash. The default faucet is off; never expose a demo configuration. Review [`security-review.md`](security-review.md) before inviting public users.
