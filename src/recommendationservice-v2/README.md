# RecommendationService v2 — Autonomous Merchandising AI Agent (COEN 424 / COEN 6313)

This directory contains the complete **v2 AI Agent** implementation of Online Boutique's `recommendationservice` for **Option B** of the Concordia University **COEN 424 / COEN 6313 Programming on Cloud** project.

## 1. Architecture & Mandatory Requirements Overview

| Requirement | Implementation in `recommendationservice-v2` |
| :--- | :--- |
| **1. Cloud Platform & Platform Feature** | Deployed on **Google Kubernetes Engine (GKE)** with **Cloud Firestore** (Serverless NoSQL), **Google Gemini API (`gemini-2.5-flash`)**, and **Kubernetes Secrets / GCP Secret Manager** for API key management. |
| **2 & 3. Data Model & NoSQL Data Store** | Preserves the `hipstershop.RecommendationService` protobuf contract (`ListRecommendationsRequest` / `ListRecommendationsResponse`) while storing shopper profiles and agent state in **Cloud Firestore** (`cloudchasersdb`, collection `user_sessions`), with a pre-seeded in-memory NoSQL fallback (`IN_MEMORY_NOSQL_STORE`) for local/offline execution. |
| **4. Microservice (v1) vs AI Agent (v2) + Strangler Pattern** | `v1` (`src/recommendationservice/`) selects 5 random non-cart products. `v2` (`src/recommendationservice-v2/`) uses a **Gemini Tool-Calling Agent** (`agent.py`) that autonomously invokes backend tools (`get_user_session_profile`, `get_cart_products_details`, `search_catalog_products`, `list_all_catalog_products`) and writes session state back to Firestore while exposing the exact same gRPC interface on port `8080`. |
| **5. Cost Monitoring & Resource Labeling** | Tracks per-request and cumulative Gemini input/output tokens and USD cost alongside compute/NoSQL cost in `metrics.py`. Kubernetes manifests label pods with `billing-variant: v1-microservice` and `billing-variant: v2-ai-agent` under `cost-center: coen424-project`. |
| **Extra Feature #1: REST / OpenAPI (SwaggerHub)** | Exposes a FastAPI OpenAPI 3.1 service (`rest_api.py` & `openapi.json`) on port `8081` alongside gRPC on port `8080`, plus Prometheus `/metrics` for Grafana / Cloud Monitoring. |

## 2. Data Model (Existing Online Boutique + v2 AI Agent Additions)

### 2.1 Existing Online Boutique Data Model (`protos/demo.proto`)

- **Recommendation Interface (unchanged between v1 and v2)**:
  - `ListRecommendationsRequest`: `{ user_id: string, product_ids: repeated string }`
  - `ListRecommendationsResponse`: `{ product_ids: repeated string }`
- **Product Catalog (`productcatalogservice`)**:
  - `Product`: `{ id, name, description, picture, price_usd: Money { currency_code, units, nanos }, categories: repeated string }`
  - Extended locally with 44 catalog items in `products_extended.json` when running standalone or as a fallback.
- **Cart State (`cartservice`, backed by Redis)**:
  - `Cart`: `{ user_id: string, items: repeated CartItem { product_id: string, quantity: int32 } }`
- **Checkout, Shipping & Ads**:
  - `OrderResult` (`order_id`, `shipping_tracking_id`, `shipping_cost`, `shipping_address: Address`, `items: repeated OrderItem`), `Ad` (`redirect_url`, `text`).

### 2.2 v2 AI Agent NoSQL Addition — Cloud Firestore (`cloudchasersdb`)

Stored in GCP project `cloud-chasers-microservices`, database `cloudchasersdb`, collection `user_sessions/{user_id}` (with automatic fallback to `IN_MEMORY_NOSQL_STORE` when Firestore is unavailable or `DISABLE_FIRESTORE=1`):

```json
{
  "user_id": "user-kitchen-pro",
  "category_affinity": "home barista, specialty coffee & kitchenware",
  "past_purchased_skus": ["6E92ZMYYFZ", "KITCH001"],
  "price_sensitivity": "low",
  "last_cart_skus": ["6E92ZMYYFZ"],
  "last_recommended_skus": ["KITCH001", "KITCH002", "KITCH003", "KITCH004", "9SIQT8TOJO"],
  "last_reasoning": "Selected complementary coffee and kitchen items matching shopper affinity.",
  "last_tokens_used": 420,
  "updated_at": "2026-12-03T17:30:00+00:00"
}
```

- **Shopper profile fields** (seeded via `seed_firestore_extended_data.py`): `user_id`, `category_affinity`, `past_purchased_skus`, `price_sensitivity`.
- **Agent state fields** (written on each v2 run via `update_user_session()` in `agentV2.py`): `last_cart_skus`, `last_recommended_skus`, `last_reasoning`, `last_tokens_used`, `updated_at`.
- **Read-time metadata**: `get_user_session()` attaches a transient `nosql_source` field (`"cloud-firestore"` or `"in-memory-nosql-fallback"`) to responses; it is not persisted in Firestore.

### 2.3 Runtime Canary Telemetry (In-Memory)

Canary rollout state (`v2_weight_pct`, per-step and cumulative `VersionStats` for v1/v2, and `history` promotion/rollback events) is maintained in memory by `CanaryTrafficManager` in `canary.py` and exposed via `/api/canary/status`, `/dashboard`, and Prometheus `/metrics`.

## 3. Canary Release and Monitoring Criteria Table

| Metric | How It Is Measured | Threshold | Action When Violated |
| :--- | :--- | :--- | :--- |
| **Availability (Error Rate)** | `failed_requests / total_requests * 100` (HTTP 5xx, non-OK gRPC status, or timeout > 2s) | `<= 2.0%` | Halt promotion & route 100% of traffic back to `v1` |
| **Latency (p95)** | 95th percentile response time (`recommendation_v2_p95_latency_ms`) | `<= 1500 ms` | Halt promotion & route 100% of traffic back to `v1` |
| **Correctness & Data Consistency** | `%` of responses where all SKUs exist in `ProductCatalogService`, exclude `request.product_ids`, have no duplicates, and conform to schema | `>= 98.0%` | Halt promotion & route 100% of traffic back to `v1` |
| **Cost per Request** | `(Gemini token cost + v2 compute/Firestore cost) / request` compared to v1 ($0.0000012/req) and $50 monthly budget | `<= $0.000500 / req` | Halt promotion & route 100% of traffic back to `v1` |

## 4. Quick Start & Demo Commands

```bash
# 1. Run the automated unit & integration tests (gRPC, AI Agent, NoSQL, Correctness, Canary & Rollback)
python3 test_v2.py

# 2. Run the Canary Controller demo (shows Step 1: 10% -> Step 2: 25% -> Step 3: 50% fault injection -> Rollback to v1)
python3 canary_controller.py --inject-fault-step 3 --fault-type error

# 3. Run the Canary Controller for full promotion (10% -> 25% -> 50% -> 100% v2)
python3 canary_controller.py --inject-fault-step 0

# 4. Seed Cloud Firestore (when authenticated with GCP)
python3 seed_firestore.py

# 5. Start the gRPC (port 8080) + FastAPI REST/Prometheus (port 8081) server locally
PRODUCT_CATALOG_SERVICE_ADDR=localhost:3550 python3 recommendation_server.py
```
