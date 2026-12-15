# Runbook: API Deployment Rollback

> **Severity**: Medium
> **Last updated**: 2024-12-28
> **Owner**: Platform Team
> **Linear Issue**: CAB-107

---

## 1. Symptoms

### When to Trigger a Rollback

| Situation | Indicators |
|-----------|------------|
| API returns 5xx errors | Error rate > 5% |
| Degraded latency | P95 > SLA threshold after deployment |
| Breaking change detected | Clients report incompatibility |
| Misconfiguration | Incorrect policies applied |

### Business Impact

| Impact | Description |
|--------|-------------|
| **Users** | API non-functional |
| **APIs** | Deployed version defective |
| **SLA** | Potential ongoing violation |

---

## 2. Quick Diagnosis (< 5 min)

### Identify Version to Rollback

```bash
# 1. Check deployment history via API
curl -s https://api.gostoa.dev/v1/deployments?api_id=<API_ID>&limit=5 | jq .

# 2. Check in GitLab
git log --oneline -10 -- apis/<API_NAME>/

# 3. Check in AWX
curl -s -H "Authorization: Bearer $AWX_TOKEN" \
  "https://awx.gostoa.dev/api/v2/jobs/?job_template=1&order_by=-created" | \
  jq '.results[:5] | .[] | {id, status, created}'

# 4. Check active version in Gateway
curl -s -u $GATEWAY_USER:$GATEWAY_PASSWORD \
  "https://vps-wm.gostoa.dev/rest/apigateway/apis/<API_ID>" | \
  jq '.apiResponse.api.apiVersion'
```

### Pre-Rollback Checklist

- [ ] Target version identified
- [ ] Rollback impact evaluated
- [ ] Clients notified if necessary
- [ ] Backup of current config done

---

## 3. Rollback Methods

### Method 1: Via Control-Plane UI (Recommended)

1. Go to https://console.gostoa.dev
2. Navigate to APIs > [API Name] > Deployments
3. Find the previous deployment (status: success)
4. Click "Rollback to this version"
5. Confirm rollback

### Method 2: Via Control-Plane API

```bash
# Trigger rollback via API
curl -X POST \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  https://api.gostoa.dev/v1/deployments/rollback \
  -d '{
    "api_id": "<API_ID>",
    "target_version": "1.0.0",
    "environment": "dev",
    "reason": "Regression detected after deployment"
  }'

# Follow rollback status
curl -s -H "Authorization: Bearer $JWT_TOKEN" \
  https://api.gostoa.dev/v1/deployments/<DEPLOYMENT_ID> | jq .
```

### Method 3: Via AWX Job Template

```bash
# Launch "Rollback API" job template
curl -X POST \
  -H "Authorization: Bearer $AWX_TOKEN" \
  -H "Content-Type: application/json" \
  https://awx.gostoa.dev/api/v2/job_templates/2/launch/ \
  -d '{
    "extra_vars": {
      "api_id": "<API_ID>",
      "api_name": "my-api",
      "target_version": "1.0.0",
      "tenant_id": "acme",
      "environment": "dev"
    }
  }'

# Follow job
curl -s -H "Authorization: Bearer $AWX_TOKEN" \
  https://awx.gostoa.dev/api/v2/jobs/<JOB_ID>/ | jq '{status, failed}'
```

### Method 4: Manual Gateway Rollback (Emergency)

```bash
# 1. Deactivate current API
curl -X PUT \
  -u $GATEWAY_USER:$GATEWAY_PASSWORD \
  "https://vps-wm.gostoa.dev/rest/apigateway/apis/<API_ID>/deactivate"

# 2. Restore previous version from Git
git checkout HEAD~1 -- apis/<API_NAME>/openapi.yaml

# 3. Re-import API
curl -X POST \
  -u $GATEWAY_USER:$GATEWAY_PASSWORD \
  -H "Content-Type: application/json" \
  "https://vps-wm.gostoa.dev/rest/apigateway/apis" \
  -d @apis/<API_NAME>/openapi.yaml

# 4. Activate restored API
curl -X PUT \
  -u $GATEWAY_USER:$GATEWAY_PASSWORD \
  "https://vps-wm.gostoa.dev/rest/apigateway/apis/<NEW_API_ID>/activate"
```

### Method 5: GitOps Rollback (ArgoCD)

```bash
# 1. View ArgoCD history
argocd app history <APP_NAME>

# 2. Rollback to previous revision
argocd app rollback <APP_NAME> <REVISION_NUMBER>

# 3. Or via kubectl
kubectl patch application <APP_NAME> -n argocd --type merge -p '{
  "operation": {
    "sync": {
      "revision": "<PREVIOUS_COMMIT_SHA>"
    }
  }
}'
```

---

## 4. Post-Rollback Verification

### Validation Checklist

- [ ] API responds correctly
- [ ] Correct version deployed
- [ ] No 5xx errors
- [ ] Normal latency
- [ ] Clients confirm functionality

### Verification Commands

```bash
# Test API
curl -s https://vps-wm.gostoa.dev/gateway/<API_PATH>/health | jq .

# Check version
curl -s -u $GATEWAY_USER:$GATEWAY_PASSWORD \
  "https://vps-wm.gostoa.dev/rest/apigateway/apis/<API_ID>" | \
  jq '.apiResponse.api | {name, apiVersion, isActive}'

# Check metrics
kubectl exec -n monitoring prometheus-0 -- \
  promtool query instant http://localhost:9090 \
  'rate(http_requests_total{api="<API_NAME>",status=~"5.."}[5m])'

# Check logs
kubectl logs -n stoa deploy/apigateway --tail=50 | grep "<API_NAME>"
```

---

## 5. Communication

### Notification Template

```markdown
## API Rollback Notice

**API**: [API_NAME]
**Environment**: [dev/staging/prod]
**Time**: [TIMESTAMP]
**From Version**: [CURRENT_VERSION]
**To Version**: [TARGET_VERSION]

### Reason
[Description of the issue]

### Impact
[Description of the impact]

### Status
- [ ] Rollback initiated
- [ ] Rollback complete
- [ ] Verification OK
- [ ] Clients notified

### Contact
Platform Team - #ops-alerts
```

---

## 6. Escalation Path

| Level | Who | When | Contact |
|-------|-----|------|---------|
| L1 | On-call DevOps | Rollback decision | Slack `#ops-alerts` |
| L2 | API Owner | Business impact validation | Per API |
| L3 | Platform Team | If rollback fails | @platform-team |

---

## 7. Prevention

### Pre-Deployment Checklist

- [ ] Automated tests passed
- [ ] OpenAPI spec reviewed
- [ ] Backward compatibility verified
- [ ] Canary deployment if possible
- [ ] Rollback plan ready

### Best Practices

1. **Blue/Green deployment** to minimize downtime
2. **Canary releases** to detect issues early
3. **Feature flags** to enable/disable functionality
4. **Automated testing** before each deployment
5. **Monitoring** of key metrics post-deployment

---

## Exit plan for each adopted project

Create a versioned plan for each project leaving STOA. Identify both chains and limit
the fallback to the services and APIs listed here.

| Project | Services and API versions | STOA chain | Pre-existing chain | Second support provider |
|---|---|---|---|---|
| | | | | |

The API Owner decides whether to authorize fallback. Define observable triggers for
the project, such as an API contract violation (a missing required response field)
or an error rate above the agreed threshold. Record the observation and its time.

Before transition, capture the baseline routing and proof that the pre-existing chain
is available. Attach the Git contract revision and expected operations, file inventory
and checksums, Keycloak access matrix, support roster and escalation route.

### Transition schedule

This fictional example takes **6 days**, including **3 days of parallel operation**.
The estimates carry no contractual commitment. Advance only when each condition holds.

| Phase | Responsible role | Estimate | Condition to proceed |
|---|---|---|---|
| Prepare | API Owner | 1 day | Confirm scope, availability of the pre-existing chain and all baseline evidence. |
| Run both chains in parallel | On-call DevOps | 3 days | Verify both chains are available and document comparisons. Record the trigger and the API Owner's authorization to fall back. |
| Fall back and verify | On-call DevOps | 1 day | Verify that all in-scope requests reach the pre-existing chain alone. Record all four checks against the baseline. |
| Decide and close | API Owner | 1 day | Record a **GO** only if all four checks pass and written support acceptance is on file. |

Use the [Pilot exit rehearsal](#pilot-exit-rehearsal) to walk through the decision.
Once the API Owner confirms the trigger and authorizes fallback, On-call DevOps routes
the affected traffic to the pre-existing chain and compares the result with the baseline.
Stay on that chain alone only if `contract`, `files`, `access` and `support` are all explicitly true.

Any failed check or missing evidence means **NO GO**. On-call DevOps restores parallel
routing, compares both chains and all four checks with the baseline again, logs the gaps,
escalates to the Platform Team and informs the API Owner. Resolve the gaps before retrying.

### Data return and verification

Reject any return with a discrepancy or missing evidence. Adapt the receiving roles per project.

| Item to return | Receiving role | Acceptance check | Evidence to keep |
|---|---|---|---|
| API contracts versioned in Git | Incoming API Owner | Import the OpenAPI contract into another gateway. Compare its version and every expected operation with the baseline. | Git revision and post-import comparison of contracts and operations |
| Files as standard S3 objects | Incoming operations lead | Compare source and returned inventories. Recompute and match every file checksum. | Compared manifests with per-file checksums |
| Keycloak access rights | Incoming identity administrator | Compare effective grants and denials. Verify that no rights were lost or added. | Before-and-after access matrix |

### Support handover

Both providers cover the same shifts from day 2 through day 6, including the parallel run.
The incumbent leads incident response and shares runbooks, open tickets and the duty roster.
The second provider shadows the incumbent and reviews how to escalate unresolved incidents
to the Platform Team and notify the API Owner. Obtain written confirmation of takeover from
the second provider naming the receiving role, covered services and accepted escalation route.
Until that evidence is on file, keep incumbent support active, extend the overlap and defer closure.

### Blank review record for each project

The required evidence is each project's versioned, reviewed plan. Obtain and document
the actual review separately. Leave the record blank until then. Reference the reviewed
revision and record “None” if the reviewer raises no reservations.

| Project | Plan version | Review date | Reviewer role | Reservations | Decision | Evidence reference |
|---|---|---|---|---|---|---|
| | | | | | | |

This offline example uses fictional data. A complete record does not imply approval.

```python
>>> def test_exit_plan_review_record(record):
...     required = ("project", "plan_version", "review_date", "reviewer_role",
...                 "reservations", "decision", "evidence_reference")
...     return all(isinstance(record.get(key), str) and record[key].strip() for key in required)
>>> sample = dict(project="Example", plan_version="v2", review_date="2030-01-15",
...               reviewer_role="API Owner", reservations="Missing support evidence",
...               decision="Revise", evidence_reference="example-review-2")
>>> test_exit_plan_review_record(sample)
True
>>> test_exit_plan_review_record({k: v for k, v in sample.items() if k != "plan_version"})
False
>>> test_exit_plan_review_record(dict(sample, evidence_reference=""))
False

```

---

## Pilot exit rehearsal

Run this tabletop exercise on paper with fictional data only. Do not change any environment,
contact anyone or publish results. Save the blank record for a later rehearsal on the pilot.

**Scope and trigger.** In the fictional Atlas pilot, both chains serve the catalog API in parallel.
The pilot chain drops a required field from `GET /items`. Limit the fallback to this API,
its returned files, access rights and support coverage.

**Prerequisites.** Assume the pre-existing chain remains available. Gather the versioned API
contract and expected operations, the files to return and their checksum manifest, the access
matrix, and the support roster and escalation route.

### Rehearsal steps

| Phase | Participants | Action and observable outcome | Evidence to keep |
|---|---|---|---|
| 1. Prepare | API Owner, On-call DevOps | The owner confirms scope. DevOps records how both chains serve the API in parallel. | Baseline routing, contract version and operations, file inventory and checksums, access matrix and support arrangements |
| 2. Simulate fallback | API Owner, On-call DevOps | The owner confirms the incompatibility and authorizes the simulation. DevOps shows all Atlas requests going to the pre-existing chain alone. | Trigger, authorization and target routing diagram |
| 3. Verify | API Owner, On-call DevOps, Platform Team | Compare the simulated state on the pre-existing chain with the baseline using the grid below. Identify differences. | Completed simulation grid with evidence references |
| 4. Decide whether to stay | API Owner | Apply the four checks to decide whether Atlas can remain on the pre-existing chain alone. | Verdict, rationale and any failed or missing checks |
| 5. Restore and escalate on `NO GO` | On-call DevOps, Platform Team | DevOps simulates the return to parallel operation and checks it against the baseline. The team reviews unresolved issues. | Restoration comparison and draft escalation |

### Verification grid

Record `True` only when the evidence meets the entire criterion. Record `False` for any mismatch.
Leave a check absent if its evidence is unavailable.

| Check | Pass criterion on the pre-existing chain | Verifier | Evidence to keep |
|---|---|---|---|
| `contract` | The API contract version and all operations match the baseline. | API Owner | Side-by-side comparison of the baseline and recovered contracts |
| `files` | The returned file inventory and every checksum match the baseline exactly. | On-call DevOps | Compared manifests with per-file checksums |
| `access` | Every grant and denial matches the baseline, with no lost or extra rights. | On-call DevOps | Before-and-after access matrix |
| `support` | The designated support team explicitly confirms it can take over and identifies the escalation route. | Platform Team | Simulated acceptance and documented escalation route |

**GO** requires all four checks to be present and explicitly `True`. Any failed check or missing
evidence means **NO GO**. In that case, On-call DevOps walks through these steps on paper.

1. Abandon the plan to stay on the pre-existing chain alone.
2. Restore the original parallel routing in the scenario.
3. Compare both chains and all four checks with the initial baseline.
4. Record any discrepancies and missing evidence.
5. Draft a technical escalation to the Platform Team and an update for the API Owner. Send neither.

### Offline decision example with fictional evidence

```python
>>> def test_pilot_exit_decision(evidence):
...     required = ("contract", "files", "access", "support")
...     return "GO" if all(evidence.get(key) is True for key in required) else "NO GO"
>>> test_pilot_exit_decision({"contract": True, "files": True, "access": True, "support": True})
'GO'
>>> test_pilot_exit_decision({"contract": True, "files": False, "access": True, "support": True})
'NO GO'
>>> test_pilot_exit_decision({"contract": True, "files": True, "access": True})
'NO GO'

```

### Blank record for the future pilot rehearsal

| Project | Date | Trigger | Participants and roles | Simulation authorization |
|---|---|---|---|---|
| | | | | |

| Check | Baseline reference | Observation after fallback | Evidence reference | Result |
|---|---|---|---|---|
| Contract | | | | |
| Files | | | | |
| Access | | | | |
| Support | | | | |

| Decision and rationale | Decision owner | Restoration and baseline comparison | Issues and missing evidence | Escalation |
|---|---|---|---|---|
| | | | | |

---

## 8. References

- [Deployment Best Practices](docs/deployment-guide.md)
- [ArgoCD Rollback](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app_rollback/)
- [Gateway API Management](docs/ibm/webmethods-gateway-api.md)

---

## Modification History

| Date | Author | Modification |
|------|--------|--------------|
| 2024-12-28 | Platform Team | Initial creation |
