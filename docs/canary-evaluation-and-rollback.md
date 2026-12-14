# Canary Evaluation and Rollback Flow

The canary evaluation flow controls how v2 is tested and promoted from a partial
traffic share to full deployment. The process evaluates v2 during the active
step and rolls traffic back 100% to v1 if a required criterion is violated.

## Step setup

The process starts by resetting the current step metrics and setting a v2 traffic
weight. The supported progressive stages are 10%, 25%, 50%, and 100%.

Each recommendation request is sent through the canary facade, which randomly
routes the request to either v1 or v2 according to the active traffic split.

- v1 runs the rule-based recommendation service.
- v2 runs the NVIDIA AI agent and Cloud Firestore-backed recommendation service.

Both versions record separate step metrics. These step measurements allow the
system to evaluate the current experimental stage instead of relying only on
older cumulative results.

## Traffic sample collection

After v1 and v2 execute a request, the flow records their step metrics. The
system then checks whether both versions have at least one sample in the current
step.

If either version is missing step samples, the process continues collecting
traffic and does not promote v2. This prevents a promotion decision from being
made without evidence from both versions.

Once both v1 and v2 have current-step samples, the flow evaluates v2 against
the configured canary criteria.

## Canary criteria

### Availability

Availability is measured by the v2 error rate:

- The error rate must be at or below 5%.
- Failed requests and observed request failures count as errors.

If this criterion fails, the flow proceeds to rollback.

### Latency

Latency is evaluated using v2's server-measured p95 response time:

- The default p95 threshold is 30,000 milliseconds.

If the p95 latency exceeds the threshold, the flow proceeds to rollback.

### Correctness

Correctness verifies the quality and consistency of v2 recommendations:

- Returned SKUs must belong to the active catalog.
- Returned SKUs must not duplicate each other.
- Returned SKUs must not already be in the shopper's cart.
- The result count must not exceed the requested maximum.

At least 95% of v2 attempts must satisfy these conditions. Failed v2 attempts
also count against correctness. 

If this criterion fails, the flow proceeds to rollback.

### Cost

Cost is evaluated using the mean estimated v2 cost per request:

- The estimated average must be at or below $0.005 per request.
- The estimate includes configured v2 infrastructure or NoSQL cost and model
  token cost.

This is an application-level estimate for promotion decisions. It is not
verified billing and does not cap an actual GCP or NVIDIA invoice.

If this criterion fails, the flow proceeds to rollback.

## Promotion

If availability, latency, correctness, and estimated cost all pass, the flow
checks the current v2 traffic weight:

- From 10%, v2 is promoted to 25%.
- From 25%, v2 is promoted to 50%.
- From 50%, v2 is promoted to 100%.
- The repository then completes the canary at 100% v2.

When a stage is promoted, the step metrics are archived or reset so the next
stage is evaluated independently.

## Automatic rollback

If any availability, latency, correctness, or cost criterion fails, the flow
rolls v2 back to 0% and routes 100% of traffic to v1.

The rollback is recorded in the canary status event history with:

- The previous v2 traffic weight
- The rollback traffic weight
- The criteria or violations that triggered the decision

After the rollback, the flow can continue collecting data while remaining on
v1. A new step can then be started with reset metrics for another evaluation.