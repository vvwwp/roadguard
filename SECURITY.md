# Security Policy

## Supported versions

RoadGuard is pre-1.0 software. Security fixes are applied to the current `main` branch; older commits and local demo images are not supported release lines.

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability. Use GitHub's private vulnerability reporting for this repository. Include affected commit, deployment context, reproduction steps, impact, and any suggested mitigation. Maintainers should acknowledge a complete report within seven days and coordinate disclosure after a fix is available.

## Deployment boundary

The Compose stack is a local demonstration with default credentials. It has no authentication, authorization, rate limiting, secret management, backup policy, or high-availability controls. Do not expose it directly to the public internet. Rotate database credentials, restrict network access, configure CORS, add authentication, and establish backup/monitoring controls before any shared deployment.
