# RecommendationService canary

Cloud Chasers extends Google Online Boutique for COEN 424 / COEN 6313 Option B.
The course extra feature is **performance and operational measurement**.
FastAPI also provides Swagger UI and a checked-in OpenAPI schema.

## Architecture and data

- The storefront uses the protobuf `ListRecommendations` contract in
  [demo.proto](../../protos/demo.proto). Requests contain a shopper ID and cart
  product IDs. Responses contain recommended product IDs. The response does
  not identify the chosen version.
- The opt-in storefront deployment routes gRPC to a process that runs both
  versions. Both the original v1 server and the canary use [the same ranking function](../recommendationservice/ranking.py).
  Each distinct cart item votes for its curated complements. Remaining ties are
  resolved by the number of cart items sharing a category, then by SKU. Empty or
  unknown carts return eligible SKUs in stable order. V1 always excludes cart items.
  The v2
  path uses NVIDIA's API and defaults to
  `nvidia/nemotron-3.5-lightning-30b-a3b`. The model chooses from profile and
  catalog tools, sees their results, and proposes SKUs. The agent filters
  IDs against its active catalog, removes duplicates and cart items, and
  limits the response to the requested size.
- The stock ProductCatalogService fixture contains nine products. When a
  gRPC catalog is configured, both versions use its returned products.
  Standalone runs use the 44-product `products_extended.json` fixture.
  Cloud Run is the standalone recommendation demo. The Kubernetes overlay
  provides full-storefront integration. See the
  [D4 review](../../docs/d4-final-review.md) for verification status.
- Online Boutique's existing product model includes ID, name, description,
  picture, price and categories. Its cart model maps a shopper ID to product
  IDs and quantities, backed by Redis. See the protobuf for the exact schema.

## Firestore sessions

The defaults are project `cloud-chasers-microservices`, database
`cloudchasersdb`, and collection `user_sessions`. Each document is keyed
by `user_id`. Profile fields are `user_id`, `category_affinity`,
`past_purchased_skus`, and `price_sensitivity`. V2 merges
`last_cart_skus`, `last_recommended_skus`, `last_reasoning`,
`last_tokens_used`, and an ISO UTC `updated_at` after a recommendation.
There is no separate audit collection. The session API adds a transient
`nosql_source` field. A missing or failed Firestore read returns a local
profile marked as fallback. A failed write is logged and the local copy
remains available. Health reports successful client initialization.
Verify persistence using an independent Firestore read.

Build the canary image from the repository root with
`docker build -f src/recommendationservice-v2/Dockerfile src`. The shared
source context includes the original v1 ranking module. The
`recommendation-v2` Skaffold profile uses this same build.

## Local development

Use PowerShell from this directory after creating a Python virtual environment:

```powershell
python -m pip install -r requirements.txt
$env:DISABLE_FIRESTORE = '1'
python -m unittest -v test_canary
python recommendation_server.py
```

The server starts gRPC on 8080 and HTTP on 8081. To run HTTP alone or use a
different port, run `python -m uvicorn rest_api:app --port 8082`. Open
`/docs`, `/dashboard`, `/api/canary/status`, or `/metrics` on the HTTP port.
Set `NVIDIA_API_KEY` privately before starting the service to exercise real
v2 requests. For a Kubernetes run, see the
[deployment instructions](../../kubernetes-manifests/README.md). Keep
the canary controls on a private or authorized demo endpoint.

## Rollout criteria and accounting

| Metric | How measured | Repository default | Action when violated |
| --- | --- | --- | --- |
| Availability | Failed v2 attempts / all v2 attempts. Includes errors and observed gRPC deadline expiration. | ≤ 5% error rate | Route all traffic to v1 |
| Latency | Nearest-rank p95 of measured v2 execution time in the current step | ≤ 30,000 ms | Route all traffic to v1 |
| Correctness | Share of v2 attempts that return valid distinct SKUs outside the cart, within the size limit. Failed attempts count against correctness. | ≥ 95% | Route all traffic to v1 |
| Cost | Mean estimated v2 infrastructure and model cost per attempt | ≤ $0.005 | Route all traffic to v1 |

Runtime overrides are visible in the status API. Snapshot the active criteria
before comparing steps. The app permits promotion once both versions have
samples; the controlled experiment adds a fixed duration and a sample floor.
Use the shared facade for the experiment. Direct diagnostic endpoints contribute
to cumulative totals while staying outside the current step.

The default estimates are $0.00000120 per v1 request and $0.00000300 base
infrastructure/NoSQL per v2 request, plus $0.06 per million input and $0.016
per million output tokens for v2. Confirm provider rates and charges separately.
Failures can consume unreported tokens. V1 fallback can add a second version
attempt for the same client request. The monthly budget and alert percentages
displayed by the application are metadata. Configure and verify actual alerts
through cloud billing.

For the repeatable experiment, evidence, and demo commands, see the
[D4 review](../../docs/d4-final-review.md).
