# Cost and Performance Monitoring Architecture

The cost and performance monitoring architecture observes both the v1 and v2
recommendation paths through a shared canary facade. It collects operational
metrics, exposes them to status and monitoring tools, and uses the measured
v2 state to support promotion and rollback decisions.

## Request flow

A storefront or REST/gRPC client sends recommendation requests to the Canary
Traffic Manager. The manager applies the configured v1/v2 traffic split, such
as 10%, 25%, 50%, or 100% v2 traffic.

Requests in the v1 share run the rule-based service. Requests in the v2 share
run the NVIDIA AI agent. The v2 path may read or update shopper session data
through Cloud Firestore before returning recommendations.

The execution results from both versions pass information to the
`VersionStats` metrics engine. v1 reports latency, success, correctness, and
compute cost. v2 additionally reports model token usage and estimated model,
compute, and NoSQL cost.

## Cost monitoring

The cost path separates v1 and v2 estimates:

- v1 uses a configured estimate for compute cost per request.
- v2 adds model token cost to a configured infrastructure/NoSQL base cost.
- Cumulative cost and average cost per request are calculated for each version.
- Token use and estimated cost are included in the v2 metrics.

The metrics engine maintains both cumulative totals and metrics for the active
canary step. Cost and token estimates are used only for operational canary decisions and
reporting. They do not cap actual provider charges.

## Performance monitoring

The metrics engine records the following performance observations:

- Total and failed request counts
- Availability, calculated from the failed request rate
- Average latency
- Server-measured p95 latency
- Correct requests
- Correctness percentage
- Requests per version

For v2, failed attempts also contribute to availability and correctness
measurement. The system preserves cumulative version metrics and active-step
version metrics so promotion can be evaluated against the current stage rather
than all prior traffic.

## Criteria evaluation

The metrics engine provides availability, p95 latency, correctness, and cost
values to the canary decision logic. The logic checks whether v2 meets these
default thresholds:

- Error rate no greater than 5%
- p95 latency no greater than 30,000 milliseconds
- Correctness no lower than 95%
- Average estimated cost no greater than $0.005 per request

Runtime threshold overrides are supported and visible through the status API.
The canary decision logic is local to the Canary Traffic Manager; it is not sent
to a separate monitoring or decision service.

If at least one criteria is violated, the decision logic routes 100% of traffic
to v1. If all criteria pass, it advances to the next stage.

## Monitoring surfaces

The metrics engine supplies data to several operator-facing surfaces:

- `/api/canary/status` exposes the traffic split, criteria, cumulative metrics,
  step metrics, active violations, and recent rollout events.
- `/metrics` exposes Prometheus gauges for version-labelled monitoring.
- The canary dashboard presents the live traffic and metric state.
- The status and Prometheus outputs can be archived as experiment evidence.

The status API and dashboard show application-level metrics. Prometheus does
not itself decide the traffic split. It collects snapshots produced by the
metrics engine.

## Control surfaces

The promote, traffic, and fault APIs trigger or modify canary behavior:

- The promote API requests evaluation and advances the next stage if it passes.
- The traffic API sets a manual v1/v2 split or resets metrics.
- The fault and threshold API injects test faults or changes criteria.

Changing traffic or thresholds does not create a separate external monitoring
decision. The APIs call the Canary Traffic Manager, which updates state and
returns the resulting status.