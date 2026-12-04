# Security policy

## Supported versions

Security fixes go to `main` and the latest published release. Older releases may
not receive backports.

## Report a vulnerability

Do not open a public issue for a security problem. Use GitHub private
vulnerability reporting:

1. Open the repository **Security** tab.
2. Choose **Advisories** → **Report a vulnerability**.
3. Include the affected commit or version, deployment method, reproduction
   steps and impact.

If private reporting is unavailable, contact the maintainer through the GitHub
profile on the repository before publishing details.

## In scope

- authentication or session bypass;
- access to another user's or device's data;
- credential, token or secret exposure;
- prompt injection that causes unintended tool execution or data exposure;
- sandbox escape, container breakout or privilege escalation;
- SQL injection or a read-only database bypass;
- malicious plugin or MCP behavior;
- backup, restore or update integrity failures.

## Out of scope

- missing features and roadmap items;
- local HTTP development settings when the server is not exposed;
- documented limits of the Bubblewrap sandbox;
- attacks that require an already compromised host or administrator account;
- self-XSS caused by pasting attacker-supplied code into a browser.

## Disclosure

Please allow time to reproduce, fix and release before public disclosure. If you
want credit, say so in the report.

## More context

- [Security overview](../docs/user/security.md)
- [Threat model](../docs/dev/security/threat-model.md)
- [Backup and restore drill](../docs/dev/runbooks/backup-restore.md)
