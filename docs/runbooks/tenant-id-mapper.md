# Tenant claim mapper

`deploy/keycloak/tenant-id-mapper.json` maps `tenant_id` to a scalar string in
access tokens, ID tokens and userinfo for `control-plane-ui`, `stoa-portal` and
`control-plane-api`. The API client remains bearer-only in Helm.

Keycloak 26.5.3 can inherit a group attribute when a user lacks a direct value.
**Only direct assignments by an administrator are valid.** Keep `tenant_id` off
every group and subgroup. Without either source, login succeeds and Keycloak
omits the claim. Never supply a default tenant.

## Read-only pre-apply check for an existing realm

Use an authorized account with full group and User Profile visibility. Obtain
the current total number of groups, including all descendants, from an
independent realm inventory. A restricted account could see a filtered list
and a matching filtered count. Stop if the inventory or visibility is uncertain.

Set `KC_BASE_URL` to the trusted HTTPS base URL before `/admin`, `REALM` to the
realm name and `GROUP_COUNT` to that total. Pipe a pre-issued bearer token from
a protected input stream on stdin. The example uses an open file descriptor 3.
Keep tokens out of arguments, logs and shell history.

```sh
python3 -B scripts/security/tenant_claim_preapply.py \
  "$KC_BASE_URL" "$REALM" --expected-groups "$GROUP_COUNT" <&3
```

The script sends only GET requests and refuses redirects. It checks that

1. `users/profile` declares exactly one `tenant_id` with `multivalued: false`
   and both `permissions.view` and `permissions.edit` equal to `["admin"]`.
   `unmanagedAttributePolicy` must be unset, `ADMIN_VIEW` or `ADMIN_EDIT`.
2. `groups/count?top=false` and the number of unique groups match the inventory.
   The script pages through `groups` and every `groups/{id}/children` until an
   empty page, advancing `first` by the number returned. It ignores embedded
   `subGroups` and checks each child count against `subGroupCount`.
3. Every `groups/{id}` response includes an `attributes` object without the
   `tenant_id` key. Even an empty value blocks application.

Exit 0 means the checks passed. **Stop on any other exit**, including a missing
field, repeated ID, incomplete page sequence or request failure. Have an
authorized operator reconcile the realm or restore visibility and rerun the
check. Repeat if the realm changes before application.

## Reconciliation limits for existing realms and clients

Fresh Compose realms and Helm bootstraps carry the mapper and profile. The
bootstrap skips existing clients. A chart update or restart alone leaves an
existing realm unchanged. After the check passes, an authorized operator can
update the existing tenant mapper on each client or its default scope from
the JSON payload. Keep one effective `tenant_id` writer per client. Preserve
other mappers, client settings and user attributes. Never overwrite the realm.

## Local verification

Run the offline checks with Python 3.11, PyYAML and Helm.

```sh
python3 -B -m unittest discover -s scripts/security -p 'test_regression_cab_*_tenant_claim.py' -v
```

For token issuance, use a local Docker context with `DOCKER_HOST` unset and
`quay.io/keycloak/keycloak:26.5.3@sha256:5a236ae4dd8ece77490115bace15a11a4d15e9cbcf58a490b95a7da2cd71d32a` already cached.

```sh
python3 -B scripts/security/tenant_claim_behaviour.py
```

The harness starts a disposable container on loopback, imports the repository
profile and mapper into a synthetic realm, and removes the container on exit.
It checks all three outputs for a direct assignment, an absent claim and a
deliberate subgroup assignment. The last case passes when Keycloak inherits
the value and the pre-apply check rejects the group. The harness also verifies
that an account can change its first name while its stored `tenant_id` stays
unchanged on an administrative reread.
