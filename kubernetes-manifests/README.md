# ./kubernetes-manifests

:warning: Kubernetes manifests provided in this directory are not directly
deployable to a cluster. They are meant to be used with `skaffold` command to
insert the correct `image:` tags.

Use the manifests in [/release](/release) directory which are configured with
pre-built public images.

## Recommendation service v2

Create a Kubernetes Secret named `recommendationservice-v2` with an
`nvidia-api-key` entry in the deployment namespace. Run
`skaffold run -p recommendation-v2` to route storefront recommendations through
the canary facade. The facade runs the original v1 algorithm and the v2 agent
behind the same gRPC method.

For local access, run `kubectl port-forward svc/recommendationservice-v2 8081:8081`.
Open `http://localhost:8081/dashboard` for the live comparison. Scrape
`/metrics` with Prometheus or read `/api/canary/status` for the JSON equivalent.
The facade's metrics are in memory and reset when the process restarts.
Promotion and rollback use samples from the current traffic step. Estimated
total cost accumulates across steps.
Version cost figures are estimates from the configured per-request
infrastructure rates and NVIDIA input and output token rates.
Both versions execute inside the same facade pod, so its Kubernetes label
identifies the shared workload. Use the version metrics to attribute estimated
cost and reconcile those estimates with cloud billing.

For a canary run, use the same storefront load and fixed duration at 10%,
25%, and 50% v2. At the end of each step, review the dashboard before calling
`POST /api/canary/promote`. To demonstrate rollback, tighten a threshold or
configure a v2 fault in `POST /api/canary/fault` and send traffic through the
facade. Use a private port-forward for the canary control endpoints.
The dashboard reads the active criteria. The overlay sets the demo thresholds
and budget estimate. Configure actual cloud budget alerts in GCP Billing.

For persistent shopper sessions, configure Firestore credentials for the v2
workload and set the project, database, and collection in the v2 manifest.
The service uses its in-memory session store when Firestore initialization fails.
For the fixed-duration experiment, evidence capture, and monitoring setup,
see the [D4 review](../docs/d4-final-review.md).
