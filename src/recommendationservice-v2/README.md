# RecommendationService v2 — Autonomous Merchandising AI Agent (COEN 424 / COEN 6313)

This directory contains the complete **v2 AI Agent** implementation of Online Boutique's `recommendationservice` for **Option B** of the Concordia University **COEN 424 / COEN 6313 Programming on Cloud** project.

## 1. Architecture & Mandatory Requirements Overview

| Requirement | Implementation in `recommendationservice-v2` |
| :--- | :--- |
| **1. Cloud Platform & Platform Feature** | Deployed on **Google Kubernetes Engine (GKE)** with **Cloud Firestore** (Serverless NoSQL), **Google Gemini API (`gemini-2.5-flash`)**, and **Kubernetes Secrets / GCP Secret Manager** for API key management. |
| **2 & 3. Data Model & NoSQL Data Store** | Preserves the `hipstershop.RecommendationService` protobuf contract (`ListRecommendationsRequest` / `ListRecommendationsResponse`) while storing shopper session context and agent reasoning telemetry in **Cloud Firestore** (`user_sessions` and `agent_recommendation_logs` collections), with a pre-seeded in-memory NoSQL fallback for local/offline execution. |
| **4. Microservice (v1) vs AI Agent (v2) + Strangler Pattern** | `v1` (`src/recommendationservice/`) selects 5 random non-cart products. `v2` (`src/recommendationservice-v2/`) uses a **Gemini Tool-Calling Agent** (`agent.py`) that autonomously invokes backend tools (`get_user_session_profile`, `get_cart_products_details`, `search_catalog_products`, `list_all_catalog_products`) and writes session state back to Firestore while exposing the exact same gRPC interface on port `8080`. |
| **5. Cost Monitoring & Resource Labeling** | Tracks per-request and cumulative Gemini input/output tokens and USD cost alongside compute/NoSQL cost in `metrics.py`. Kubernetes manifests label pods with `billing-variant: v1-microservice` and `billing-variant: v2-ai-agent` under `cost-center: coen424-project`. |
| **Extra Feature #1: REST / OpenAPI (SwaggerHub)** | Exposes a FastAPI OpenAPI 3.1 service (`rest_api.py` & `openapi.json`) on port `8081` alongside gRPC on port `8080`, plus Prometheus `/metrics` for Grafana / Cloud Monitoring. |

## 2. Data Model (Proto + NoSQL Cloud Firestore Schema)

1. **gRPC Protobuf Interface (`protos/demo.proto` — unchanged between v1 and v2)**:
   - `ListRecommendationsRequest`: `{ user_id: string, product_ids: repeated string }`
   - `ListRecommendationsResponse`: `{ product_ids: repeated string }`
2. **Cloud Firestore Collection `user_sessions/{user_id}`**:
   ```json
   {
     "user_id": "user-concordia-99",
     "category_affinity": "accessories, clothing & summer fashion",
     "past_purchased_skus": ["OLJCESPC7Z"],
     "price_sensitivity": "medium",
     "interaction_count": 3,
     "last_cart_skus": ["OLJCESPC7Z", "66VCHSJNUP"],
     "last_recommended_skus": ["1YMWWN1N4O", "L9ECAV7KIM", "2ZYFJ3GM2N", "0PUK6V6EV0", "LS4PSXUNUM"],
     "last_reasoning": "Queried Firestore profile and inspected cart items via ProductCatalogService...",
     "last_tokens_used": 340,
     "last_cost_usd": 0.000051,
     "updated_at": "2026-10-23T21:55:00+00:00"
   }
   ```
3. **Cloud Firestore Collection `agent_recommendation_logs/{auto_id}`**:
   Stores per-request audit logs (`user_id`, `cart_skus`, `recommended_skus`, `reasoning`, `tokens_used`, `cost_usd`, `timestamp`, `version`).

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
