# D4 final review and evidence

Implementation baseline: [Cloud Chasers main at 6ce84932](https://github.com/CLOUD-CHASERS-COEN424/microservices-demo/commit/6ce84932832450635a0932d6fe09799c7538bae4).
This review also includes local follow-up edits. The assignment authority is
`Project_Description-Fall2026_Updated.pdf`, pp. 1–7. The D4 slide draft was
reviewed as supplied in `D3 Presentation (1).pptx`. The local file named
`COEN424_D3_Technical_Blueprint_Cost_Monitoring.pptm` describes a separate
Option A project. Its Azure architecture and cost assumptions do not apply here.

| Requirement | Evidence and remaining work |
| --- | --- |
| 1. Cloud platform and platform feature | Standalone RecommendationService REST demo is reachable on Cloud Run. Firestore client initialization is reported. [NEEDS EVIDENCE: live full Online Boutique storefront URL and configuration, deployed revision/image/commit, and platform feature evidence.] The local Kustomize render verifies wiring only. |
| 2. Data model | Source and [service README](../src/recommendationservice-v2/README.md) document the existing protobuf/product/cart models and added shopper session document. |
| 3. Managed NoSQL | Source implements Firestore reads and merge writes with in-memory fallback. [NEEDS EVIDENCE: independent read of a dedicated test shopper after a real recommendation.] |
| 4. Two versions and canary | Source and mocked tests verify unchanged gRPC, weighted routing, model tools, per-step criteria and rollback. Cloud status history confirms real control-state transitions. [NEEDS EVIDENCE: matching fixed-duration workloads and raw snapshots at 10%, 25%, and 50%.] |
| 5. Cost and budget | Application exports per-version estimates. One shared facade label cannot allocate billed infrastructure per version. [NEEDS EVIDENCE: real budget scope, amount, alert thresholds, creation date vs first deployment date, GCP spend and NVIDIA usage/charges.] |
| 6. GitHub sharing | Source repo exists. [NEEDS EVIDENCE: report/source shared with PoD and lecturer, as directed by the brief.] |
| Canary monitoring | Public endpoint and dashboard returned HTTP 200. A temporary local Prometheus instance collected version data from Cloud Run. [NEEDS EVIDENCE: experiment dashboard screenshot and time series aligned with all traffic steps.] |
| Extra feature | Performance and operational measurement is implemented and live metrics are observable. The formal comparison still needs controlled load. |
| D4.1 | Eight-slide draft covers service, architecture, agent, cost and demo. Correct the claims below, assign presenter/demo/Q&A roles, and rehearse the 15-minute run. |
| D4.2 | [NEEDS EVIDENCE: group ID, teammate roles, final IEEE report, exported presentation and verified source package.] |

## Cloud Run observation and historical slide evidence

The [standalone Cloud Run dashboard](https://recommendationservice-v2-425932174785.northamerica-northeast1.run.app/dashboard)
and `/metrics` responded successfully. The [read-only status snapshot](canary-evidence/2026-12-03-cloud-run-status.json)
was captured 3 December 2026 at 14:07 Toronto time. It showed 50% v2,
nine v1 and eleven v2 attempts in the current step, 0 errors in both,
100% correctness in both, p95 of 1.05 ms and 32,324.02 ms respectively,
89,842 v2 tokens, and estimated means of $0.00000120 and $0.00043549.
This snapshot is an observation of the demo. The load schedule, start time
and full distribution of the preceding steps were unavailable.

The event history verifies a 10% → 25% promotion at 13:24 Toronto time
and 25% → 0% rollback at 13:25 for 75% correctness against the 95% minimum.
An earlier event records 39,718.45 ms against the original 30,000 ms
latency threshold and a rollback. The saved live snapshot shows an override
of 60,000 ms. Use 30,000 ms as the repository default, and cite 60,000 ms
as the slide-reported demo setting, also observed in the later snapshot.
Keep the runs separate in your report.

The slides report 17 v1 and 4 v2 requests at 25%, 0 errors on both,
100% and 75% correctness, p95 1.24 ms and 10.22 s, and estimated means
$0.00000120 and $0.00043282. They separately report 73 v1 and 8 v2
requests with estimated totals $0.00008760 and $0.00353142
($0.00361902 combined). Original per-run snapshots were unavailable.
The live event corroborates the correctness rollback, but does not verify
the rest of the slide figures or the fixed-duration experiment.

The [Prometheus evidence](canary-evidence/2026-12-03-prometheus-scrape.json)
contains an UP scrape and v1/v2 time series from a temporary local collector.
Reproduce a scrape without model calls:

```powershell
$cfg = (Resolve-Path kubernetes-recommendation-canary/prometheus-cloud-run.yml).Path
docker run --rm -p 127.0.0.1:9090:9090 --mount "type=bind,source=$cfg,target=/etc/prometheus/prometheus.yml,readonly" prom/prometheus
```

Open `http://127.0.0.1:9090/targets` and query
`recommendation_canary_total_requests` in the Prometheus UI. Capture the
active target and v1/v2 chart beside the app dashboard. This collector is
temporary. It does not establish a permanent cloud monitoring service.
[Prometheus setup reference](https://prometheus.io/docs/prometheus/latest/installation/)

## Controlled experiment and demo

Coordinate with the deployment owner. Use one serving revision and one active
instance, with no unrelated requests or concurrent control changes. The facade
keeps state in memory and resets it on restart. Before changing anything,
archive `GET /api/canary/status`, deployment revision, dashboard images, and
any existing result files. Default thresholds and metric definitions are in the
[service README](../src/recommendationservice-v2/README.md). Record the actual
thresholds from the initial status and keep them fixed through the comparison.
Do not run the experiment on a shared public demo while teammates are using it.

Proposed plan for approval: 300 seconds per stage, 1 request/second, same known
catalog SKU and five dedicated shopper IDs, up to 61 concurrent client requests,
60-second HTTP timeout, minimum 20 completed attempts **per version per stage**.
Use the storefront workload and gRPC with comparable pacing if the full stack
is available. The script below exercises the shared REST facade and records that
transport explicitly. The planned stages total 900 HTTP requests and roughly
255 v2 attempts at the configured weights. Budget for the upper bound of
900 v2 attempts and up to five model calls per attempt. Each call requests up
to 8,192 output tokens. Confirm input token assumptions, provider rates, cloud
costs and the approved cap with the project owner first. The app's per-request
threshold is an operational estimate. It cannot cap an invoice.

For an approved isolated run, start monitoring, clear faults, and reset the
step to 10% only after preserving earlier metrics. Use a base URL you own,
such as a private port-forward. `OLJCESPC7Z` exists in both repo fixtures.

```powershell
$base = 'http://127.0.0.1:8081'
New-Item -ItemType Directory -Force evidence | Out-Null
curl.exe -fsS "$base/api/canary/status" -o evidence/before-reset.json
Invoke-RestMethod "$base/api/canary/traffic" -Method Post -ContentType application/json -Body '{"v2_weight_pct":10,"reset_metrics":true}'
python src/recommendationservice-v2/run_canary_step.py --base-url $base --weight 10 --seconds 300 --rate 1 --timeout 60 --shopper-prefix d4-canary --cart-sku OLJCESPC7Z --out evidence/step-10.json
```

Each output keeps before/after status, client latency, per-request response
version or error, and model tokens returned by the response. Wait for in-flight
requests to finish. Before promoting, check the fixed-duration window, sample
floor, end weight, thresholds, faults, client timeouts, and metric snapshot.
A fallback can count as one attempt in each version. Report observed client
responses and version attempts separately. Client timeouts and network delay
are measured separately from server execution latency. The upstream NVIDIA
HTTP call has a 120-second timeout per turn. A client timeout does not
necessarily cancel model work, so drain in-flight requests and account for
unreported usage before comparing steps. On a failed criterion,
save the rollback and investigate. If the sample floor is missed, mark the run
inconclusive and agree on a revised plan for all steps. Do not force promotion.

With a passing step, call `POST /api/canary/promote` in Swagger. Repeat the same
script at `--weight 25 --out evidence/step-25.json` and then
`--weight 50 --out evidence/step-50.json`, keeping remaining arguments the
same. Promote to 100% only after the last evidence is saved and all gates pass.

For the separate demo, archive the run and return to a clean 10% step. Gather
successful v1 and v2 samples through `POST /api/recommendations`, then call
`POST /api/canary/promote` and show 25%. Call `POST /api/canary/fault` with
`{"corrupt_output":true}`. Continue the same facade requests until v2 handles
one. Show the successful HTTP status, invalid SKU, zero transport errors for
that response, and the dashboard rollback from 25% to 0%. Save the screenshot
and status JSON before clearing the fault. If live model access fails, use the
saved demonstration recording and label any mocked replay as local.

## Firestore, revision, and billing evidence

- In Cloud Run → Services → recommendationservice-v2 → Revisions, record the
  serving revision, image digest and build commit, container/network settings,
  and instance bounds. Capture the full storefront URL and its deployment
  details separately, if available. Do not copy secrets.
  [Cloud Run revisions](https://cloud.google.com/run/docs/managing/revisions)
- In Firestore Studio, open `cloudchasersdb/user_sessions/d4-persistence-check`
  and record its initial state. Send one authorized real v2 request with that
  shopper ID outside the canary experiment. Independently refresh Firestore
  Studio and capture the cart, recommendations, token count and timestamp.
  The independent console read establishes persistence without a restart.
  Local Application Default Credentials were unavailable during this review.
  [Firestore Studio](https://cloud.google.com/firestore/docs/using-console)
- In GCP Billing → Budgets & alerts, capture the amount, project scope,
  thresholds and creation evidence, and compare against the first deployment.
  Export billing totals for the experiment date range and capture NVIDIA usage
  or credits from the account owner. Application metadata showing $50 and
  50/80/100% is not alert evidence. Keep actual shared charges separate from
  per-request estimates and explain the shared-workload attribution limitation.
  [Cloud Billing budgets](https://cloud.google.com/billing/docs/how-to/budgets)

## Slide corrections and submission

Preserve the eight-slide style and existing notes. On slide 3, label the
storefront integration as the Kubernetes deployment path, and label Cloud Run
as a standalone service. On slides 4 and 8, describe Firestore writes as
implemented until the independent persistence check is captured. On slide 5,
label both the sample totals and cost per request as estimated. Replace the
alert claim with configured app metadata and separate actual billing evidence
if supplied. On slide 6, distinguish the default 30 s threshold from the 60 s
demo override. On slide 7, retain the figures as historical slide-reported
results and add separate controlled-run evidence. On slide 8, use
“server-measured p95” for dashboard measurements unless independent
end-to-end client timings substantiate the claim. Use 3 minutes for the
service and architecture, 3 for agent/data and deployment, 3 for metrics/cost,
and 6 for the promotion/rollback demo and limitations. Assign talk, demo,
and Q&A roles before rehearsal. Record a backup demo showing the URL,
dashboard, promotion, fault and rollback event. Save sanitized snapshots.

- `D4-report-[GroupID].pdf` — 5–8 IEEE-format pages including figures and
  references. Cover problem, goals, assumptions, implementation, data,
  migration, comparison, costs, discussion, contributions, and source and
  service URLs. Include the four-column criteria table and explain the
  evidence gaps. [NEEDS EVIDENCE: group ID and each member's actual contribution.]
- `D4-presentation-[GroupID].pdf` — export the approved slide revision.
  Keep the source deck and backup recording separate. Verify all slides
  and figures render and match the timed demo.
- `D4-project-[GroupID].zip` — after the team reviews and commits all intended
  source and sanitized evidence, run `git archive --format=zip --output
  "../D4-project-[GroupID].zip" HEAD` after replacing the group ID and checking
  that the output file does not already exist. Review `git ls-tree -r --name-only HEAD`
  before packaging. Verify the zip includes source, protobuf, manifests,
  tests, documentation, and approved evidence, and excludes credentials,
  local virtual environments, and caches. Extract to a temporary directory
  and rerun the smoke tests before submitting.
