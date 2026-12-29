# Security Policy

## Supported versions

The platform support policy covers **2.x**. Platform **1.x** is no longer
supported. Component tags have independent version numbers. For example,
a 1.x portal tag does not identify a 1.x platform release.

Components are released often. The [releases page](https://github.com/stoa-platform/stoa/releases)
lists the latest version of each one.

| Component | Tag to identify in a report |
| --- | --- |
| Platform | `v2.x.y` |
| Gateway | `stoa-gateway-v0.x.y` |
| Go tools | `stoa-go-v0.x.y` |
| Control plane API | `control-plane-api-v1.x.y` |
| Console | `control-plane-ui-v1.x.y` |
| Portal | `portal-v1.x.y` |

Report the version you actually run, even if it is older or you are unsure
whether it is supported. A release tag alone does not establish a backport
policy. Check the advisory for affected versions and upgrade guidance.

## Reporting a vulnerability

Please keep reports private. Use either of these channels.

- Email [security@gostoa.dev](mailto:security@gostoa.dev).
- [Report a vulnerability privately on GitHub](https://github.com/stoa-platform/stoa/security/advisories/new).

Do not post details in public issues, discussions or pull requests. Include
the component, tag or commit, relevant configuration, steps to reproduce in
an authorized test environment and the expected and observed impact. Remove
credentials, personal data and other sensitive information from examples and logs.

### What happens next

1. We acknowledge receipt within 48 hours.
2. Maintainers assess severity, affected versions and possible mitigations privately.
3. For confirmed vulnerabilities, maintainers work on a fix and coordinate disclosure with the reporter.

### Security advisories and CVEs

Check [GitHub Security Advisories](https://github.com/stoa-platform/stoa/security/advisories)
and the release notes for impact, affected and fixed versions, workarounds
and upgrade instructions. Include any existing advisory or CVE identifier
in your report. You can report an issue without one.

For an eligible vulnerability without an existing CVE, maintainers can
[request a CVE through GitHub](https://docs.github.com/en/code-security/security-advisories/working-with-repository-security-advisories/about-repository-security-advisories).
Where assigned, the CVE is listed alongside the GitHub advisory identifier (GHSA).

See the [vulnerability handling process](docs/security/vulnerability-handling.md)
for triage, remediation, disclosure and notification practices.

### Safe Harbor

We support responsible disclosure and will not take legal action against researchers who:

- Make a good faith effort to avoid privacy violations, destruction of data, and interruption of our services
- Only interact with accounts they own or with explicit permission
- Do not exploit a security issue beyond the minimum necessary to demonstrate it
- Report findings to us before disclosing them publicly

## Security Best Practices

When deploying STOA Platform:

1. **Use TLS everywhere** - All external endpoints should use HTTPS
2. **Rotate secrets regularly** - API keys, tokens, and passwords should be rotated
3. **Apply least privilege** - Use RBAC to limit access to minimum required
4. **Keep dependencies updated** - Regularly update all dependencies
5. **Monitor audit logs** - Review authentication and authorization events
6. **Use network policies** - Implement Kubernetes network policies for isolation

## Security Features

STOA Platform includes the following security features:

- **OIDC Authentication** via Keycloak
- **Role-Based Access Control (RBAC)** with four predefined roles
- **Multi-tenant isolation** with namespace separation
- **OPA Policy Engine** for fine-grained authorization
- **Audit logging** for all API operations
- **Secret management** via HashiCorp Vault integration
