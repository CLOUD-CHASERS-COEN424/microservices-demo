"""Send fixed-rate REST traffic through one active canary step and save evidence."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def get_status(base_url):
    with urlopen(base_url + "/api/canary/status", timeout=5) as response:
        return json.load(response)


def recommend(base_url, shopper, cart, timeout):
    request = Request(
        base_url + "/api/recommendations",
        data=json.dumps({"user_id": shopper, "product_ids": cart, "max_results": 5}).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    result = {}
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
            result = {
                "status": response.status,
                "served_by": payload["served_by_version"],
                "model_tokens": payload["tokens_used"],
            }
    except HTTPError as exc:
        result = {"status": exc.code}
    except (URLError, TimeoutError, ConnectionError, ValueError, KeyError) as exc:
        result = {"transport_error": type(exc).__name__}
    result["client_ms"] = round((time.monotonic() - started) * 1000, 2)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--weight", type=int, choices=(10, 25, 50), required=True)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--rate", type=int, required=True, help="Requests per second")
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--shopper-prefix", required=True)
    parser.add_argument("--cart-sku", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if min(args.seconds, args.rate, args.timeout) <= 0:
        parser.error("duration, rate and timeout must be positive")
    base_url = args.base_url.rstrip("/")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output:
        before = get_status(base_url)
        if before["traffic_split"]["v2_ai_agent_weight_pct"] != args.weight:
            parser.error("active traffic weight differs from --weight")
        if any(before[f"{version}_step_metrics"]["total_requests"] for version in ("v1", "v2")):
            parser.error("current step already has samples; archive them and start a fresh step")
        if any(before["fault_injection"].values()):
            parser.error("fault injection must be off during a normal-load step")
        workers = int(args.rate * args.timeout) + 1
        started_at = datetime.now(timezone.utc).isoformat()
        start = time.monotonic()
        futures = []
        stop_reason = None
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for index in range(args.seconds * args.rate):
                scheduled = start + index / args.rate
                time.sleep(max(0, scheduled - time.monotonic()))
                if index and index % (5 * args.rate) == 0:
                    try:
                        status = get_status(base_url)
                    except (URLError, TimeoutError) as exc:
                        stop_reason = f"status check failed: {type(exc).__name__}"
                        break
                    if status["traffic_split"]["v2_ai_agent_weight_pct"] != args.weight:
                        stop_reason = "traffic weight changed"
                        break
                if time.monotonic() >= scheduled + 1 / args.rate:
                    stop_reason = "could not maintain request pacing"
                    break
                futures.append(pool.submit(
                    recommend, base_url, f"{args.shopper_prefix}-{index % 5}",
                    [args.cart_sku], args.timeout,
                ))
            requests = [future.result() for future in futures]
        try:
            after = get_status(base_url)
        except (URLError, TimeoutError, ValueError) as exc:
            after = None
            stop_reason = stop_reason or f"final status unavailable: {type(exc).__name__}"
        json.dump({
            "started_at": started_at,
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "base_url": base_url,
            "configured_weight_pct": args.weight,
            "duration_seconds": args.seconds,
            "requests_per_second": args.rate,
            "client_timeout_seconds": args.timeout,
            "maximum_concurrency": workers,
            "cart_sku": args.cart_sku,
            "shopper_prefix": args.shopper_prefix,
            "stop_reason": stop_reason,
            "before": before,
            "requests": requests,
            "after": after,
        }, output, indent=2)
        output.write("\n")
    print(f"Saved {len(requests)} client results to {args.out}")


if __name__ == "__main__":
    main()
