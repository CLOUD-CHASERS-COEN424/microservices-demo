# Vibe Coding: AI-Augmented Development, Prompts & Configuration

This document records the reproducible AI configuration, production prompts, development prompts, and traceable engineering decisions used by **Team Cloud Chasers** for **COEN 424 / COEN 6313 (Fall 2026) — Option B (Google Online Boutique)**.

---

## 1. Runtime AI Model & API Vendor Configuration

| Parameter | Value |
| :--- | :--- |
| **API Vendor** | NVIDIA Build (`https://integrate.api.nvidia.com/v1/chat/completions`) |
| **Model ID** | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| **Temperature / Max Tokens** | `temperature = 0.2`, `max_tokens = 8192`, `stream = false`, `tool_choice = "auto"` |
| **Max Tool-Calling Turns** | Up to 4 sequential turns + 1 final JSON-only synthesis pass |
| **Configured Token Pricing** | `$0.06 / 1M` input tokens · `$0.016 / 1M` output tokens |
| **Secret Management** | `NVIDIA_API_KEY` injected via GCP Secret Manager (Cloud Run) and Kubernetes Secrets (`secretKeyRef: recommendationservice-v2/nvidia-api-key`); zero keys stored in Git |
| **Cloud Platform & NoSQL** | GCP Project `cloud-chasers-microservices` · Cloud Run (`northamerica-northeast1`, `--max-instances=1`) · Cloud Firestore (`cloudchasersdb`, collection `user_sessions/{user_id}`) |
| **Cost Guardrails** | `$50.00` monthly GCP Billing Budget (50% / 80% / 100% alerts) · Canary cap `<= $0.005 / req` · Resource labels (`cost-center=coen424-project`, `billing-variant`) |

---

## 2. Production Agent System Prompt & Tool Schemas (`src/recommendationservice-v2/agentV2.py`)

### System Instruction
> You are RecEngine-AI, an autonomous e-commerce merchandising AI agent for Online Boutique.
> To handle a recommendation request:
> 1. Call `get_user_session_profile` to retrieve the shopper's `category_affinity`, `past_purchased_skus`, and `price_sensitivity`.
> 2. Call `get_cart_products_details` to see the exact items and categories currently in the shopper's cart.
> 3. Call `search_catalog_products` or `list_all_catalog_products` to browse the 44-item product catalog.
> 4. Select exactly `max_results` highly relevant, complementary product IDs from the catalog that are NOT in `cart_product_ids`, prioritizing items that directly complement the cart items and match the shopper's `category_affinity` and `price_sensitivity`.
> Respond ONLY with a valid JSON object matching this exact schema:
> `{"recommended_product_ids": ["SKU1", "SKU2"], "reasoning_summary": "Concise explanation of why these specific SKUs complement the cart and user profile."}`

### Registered Backend Tools
1. `get_user_session_profile(shopper_user_id: string)` — Reads shopper affinity, past purchases, and price sensitivity from Cloud Firestore (`user_sessions/{user_id}`), falling back to `IN_MEMORY_NOSQL_STORE` if offline.
2. `get_cart_products_details(sku_ids: string[])` — Resolves cart SKUs against `ProductCatalogService` (gRPC) or the 44-SKU `products_extended.json` fixture.
3. `search_catalog_products(query: string)` — Searches catalog names, descriptions, and categories for complementary candidates.
4. `list_all_catalog_products(max_price_usd?: number)` — Lists available catalog items with an optional price ceiling.

---

## 3. AI-Assisted Development Workflow & Key Prompts

AI coding assistants were used iteratively across implementation, codebase auditing, test generation, and documentation, with every generated change reviewed by the team and verified against automated unit tests (`test_canary.py`) and live Cloud Run benchmarks.

| Stage | Representative Prompt Used | Resulting Artifact / Verification |
| :--- | :--- | :--- |
| **v2 Agent & Firestore** | *"Implement an autonomous tool-calling recommendation agent in Python that preserves `hipstershop.RecommendationService` (`ListRecommendations`), queries Cloud Firestore `user_sessions/{user_id}`, calls catalog tools, and validates returned SKUs against the catalog and cart."* | `src/recommendationservice-v2/agentV2.py`, `recommendation_server.py`, `seed_firestore_extended_data.py` |
| **Strangler Canary & Rollback** | *"Build a thread-safe `CanaryTrafficManager` supporting 10%→25%→50%→100% traffic splitting, per-step metric isolation so prior successes cannot mask new failures, fault injection (`error_rate`, `extra_latency_ms`, `corrupt_output`), and automatic rollback to 0% v2."* | `src/recommendationservice-v2/canary.py`, `test_canary.py` (3/3 unit tests passing) |
| **Observability & REST API** | *"Expose FastAPI endpoints for v1, v2, canary routing/control, a live auto-refreshing HTML dashboard (`/dashboard`), Prometheus gauges (`/metrics`), and regenerate `openapi.json` with the live Cloud Run server URL."* | `src/recommendationservice-v2/rest_api.py`, `dashboard.html`, `openapi.json` |
| **Codebase Audit & Fixes** | *"Audit the repository against the COEN 424/6313 Option B rubric, identify bugs or spec mismatches, and verify our 80-request 4-step canary results and v1 vs. v2 cost breakdown."* | Fixed 10× output-token divisor bug, aligned `README.md` Firestore schema, tuned latency threshold, verified 80-request benchmark |

---

## 4. Traceable Engineering Decisions (ADR Log)

1. **Preserving the Unchanged gRPC Contract (`protos/demo.proto`):** Kept `ListRecommendationsRequest` / `ListRecommendationsResponse` identical between `v1` and `v2` so Online Boutique's `frontend` requires zero code changes (`kubernetes-recommendation-canary/kustomization.yaml` only updates `RECOMMENDATION_SERVICE_ADDR`).
2. **Model Vendor Switch to NVIDIA Build (`nvidia/nemotron-3.5-lightning-30b-a3b`):** Migrated from earlier Gemini/OpenRouter prototypes to NVIDIA Build for predictable low token pricing (`$0.06 / $0.016` per 1M tokens) and OpenAI-compatible tool-calling support.
3. **Serverless Cloud Run + Cloud Firestore over Always-On GKE:** Deployed the live public facade on Cloud Run (`--max-instances=1`) and Cloud Firestore so idle resources scale to zero, keeping the 80-request benchmark spend to `$0.0175` (`0.035%` of the `$50` monthly budget) while retaining full Kubernetes/Skaffold manifests (`skaffold.yaml` `recommendation-v2` profile) for cluster deployment.
4. **Two-Layer Hallucination Defense:** Combined pre-response filtering (`_filter_valid_skus()` in `agentV2.py`) with an independent 5-rule canary consistency gate (`_check_consistency()` in `canary.py`) because LLMs can return HTTP 200 with fabricated or duplicate SKUs.
5. **Per-Step Metric Isolation & Latency Threshold Calibration:** Separated `_step_v1`/`_step_v2` from cumulative stats (`v1_stats`/`v2_stats`) so earlier passing steps cannot hide regressions. After an initial `30 s` p95 threshold triggered a real automatic rollback on a `39.72 s` multi-turn LLM call, we calibrated the demo threshold to `60 s` and validated rollback deterministically via `INVALID-SKU-999` (`corrupt_output=true`, dropping correctness to `75% < 95%`).
6. **Bug Caught During Audit — Output Token Cost Divisor:** Fixed an early pricing calculation bug in `agentV2.py` where output tokens were divided by `100,000` instead of `1,000,000`, unifying per-request cost calculation between `agentV2.py` and `canary.py`.

---

## 5. Reproducibility Commands

```bash
# 1. Run canary unit tests (promotion gating, per-step isolation, deadline timeout)
cd src/recommendationservice-v2
python3 -m unittest test_canary.py -v

# 2. Regenerate OpenAPI 3.1 spec from rest_api.py
DISABLE_FIRESTORE=1 python3 -c "
import json; from rest_api import app
spec = app.openapi()
spec['servers'][0] = {'url': '[https://recommendationservice-v2-425932174785.northamerica-northeast1.run.app](https://recommendationservice-v2-425932174785.northamerica-northeast1.run.app)', 'description': 'Cloud Run Production Server'}
open('openapi.json', 'w').write(json.dumps(spec, indent=2) + '\n')
"

# 3. Deploy updated service to Cloud Run (preserves Secret Manager NVIDIA_MODEL & NVIDIA_API_KEY)
gcloud run deploy recommendationservice-v2 \
  --source . \
  --region northamerica-northeast1 \
  --allow-unauthenticated \
  --port 8080 \
  --command uvicorn \
  --args "rest_api:app,--host,0.0.0.0,--port,8080" \
  --max-instances 1
