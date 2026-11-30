# Dashboard auth gate & crash-loop (v0.21.6+)

## Symptom

`hermes-dashboard.service` (or `hermes dashboard --host 0.0.0.0 --insecure`) exits
`status=1` and `Restart=always` crash-loops it every ~5s. `systemctl status` shows
`activating (auto-restart)`, and `errors.log` repeats:

> --insecure no longer bypasses dashboard authentication. A non-loopback bind
> (0.0.0.0) now ALWAYS requires an auth provider ...

## Root cause

The June-2026 hardening made `--insecure` a no-op. A non-loopback bind (`0.0.0.0`,
or any Tailscale/VPN interface) always requires an auth provider — `basic_auth`
password or OAuth. With neither configured, the dashboard refuses to bind and
exits 1. Before the hardening the same unit was wide open (`0.0.0.0` + `--insecure`
= no auth on the public interface); the crash-loop is the hardening correctly
refusing that.

## Fix A — loopback + tunnel (no password)

Bind loopback and drop `--insecure` in the unit:

```
ExecStart=... hermes dashboard --host 127.0.0.1 --port 9119 --no-open --skip-build
```

`systemctl daemon-reload && systemctl restart hermes-dashboard`. Reach it via SSH
tunnel (`ssh -L 9119:127.0.0.1:9119 <host>`) or Tailscale. Loopback binds need no
auth provider.

## Fix B — non-loopback + password (direct Tailscale/VPN access)

1. Compute the scrypt hash with the VENV python (the plugin imports `httpx`, which
   the system python lacks):

   ```
   /usr/local/lib/hermes-agent/venv/bin/python3 -c "from plugins.dashboard_auth.basic import hash_password; print(hash_password('PW'))"
   ```

2. Set creds + a stable signing secret (without `secret`, every restart
   invalidates sessions — a random per-process key is used otherwise):

   ```
   hermes config set dashboard.basic_auth.username <user>
   hermes config set dashboard.basic_auth.password_hash '<scrypt$...>'
   hermes config set dashboard.basic_auth.secret "$(openssl rand -base64 32)"
   ```

3. Keep `--host 0.0.0.0`, drop `--insecure`, restart.

## Verify login works

Login is `POST /auth/password-login` and REQUIRES a `provider` field in the JSON
body (a 422 `Field required` on `body.provider` means you omitted it):

```
curl -s -c /tmp/c.txt -X POST http://127.0.0.1:9119/auth/password-login \
  -H 'Content-Type: application/json' \
  -d '{"provider":"basic","username":"<user>","password":"PW"}'
curl -s -b /tmp/c.txt -o /dev/null -w "%{http_code}\n" http://127.0.0.1:9119/   # → 200
```

Unauthenticated requests 302-redirect to `/login?next=...` — that is the auth
gate working, not a bug. Basic-auth login is form/session based, NOT HTTP Basic:
`curl -u` will NOT work (the `Authorization: Basic` header is ignored).

## Security note

`basic_auth` is a single shared credential with no MFA — the docs flag it as
trusted-network only (fine over Tailscale, not for the public internet). For a
public bind use OAuth (`hermes dashboard register`).
