# Security Policy

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

- Use **GitHub Security Advisories** on this repository: <https://github.com/Myselfnandha/TPot.G/security/advisories/new>
- Include the TPot.G version, platform (Linux / Windows / macOS / Docker / Android Phone or TV), reproduction steps, and impact.
- **Target response**: acknowledgement within 72 hours; fix or mitigation plan within 30 days.

## Security Model & Configuration

See [docs/SECURITY.md](docs/SECURITY.md) and the **Safety, Security & Responsible Use** section of [README.md](README.md) for details on:

- Loopback-only default binding (`127.0.0.1:8088` and `127.0.0.1:8099`)
- `ALLOWED_HOSTS` allow-listing and reverse-proxy hardening
- Scoped, revocable `tvlan_` LAN device tokens
- Session and secret file protections (`0600`, excluded from git and release artifacts)
