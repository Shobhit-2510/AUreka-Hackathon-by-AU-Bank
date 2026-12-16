import requests


def evaluate_alerts(status_snapshot: dict) -> list[dict[str, str]]:
    """Evaluate crawl status and latest run for stale-index, failure, and conflict alerts."""
    alerts: list[dict[str, str]] = []
    if status_snapshot.get("is_stale"):
        last_ok = status_snapshot.get("last_successful_at") or "never"
        hours = status_snapshot.get("refresh_interval_hours", 24)
        alerts.append(
            {
                "type": "stale_index",
                "severity": "warning",
                "message": f"Knowledge index is stale (last successful crawl: {last_ok}, threshold: {hours}h).",
            }
        )

    latest = status_snapshot.get("latest_run") or {}
    errors = latest.get("errors") or []
    if any(err.get("url") == "__pipeline__" for err in errors):
        alerts.append(
            {
                "type": "crawl_failure",
                "severity": "error",
                "message": f"Ingestion pipeline failed: {errors[0].get('reason', 'unknown error')}",
            }
        )
    elif (failed_count := int(latest.get("urls_failed", 0) or 0)) > 0:
        alerts.append(
            {
                "type": "crawl_failure",
                "severity": "warning",
                "message": f"Latest crawl recorded {failed_count} failed URL(s).",
            }
        )

    if conflicts := latest.get("conflicts") or []:
        alerts.append(
            {
                "type": "content_conflict",
                "severity": "warning",
                "message": f"Detected {len(conflicts)} cross-page content conflict(s).",
            }
        )
    return alerts


def dispatch_alerts(webhook_url: str, alerts: list[dict[str, str]]) -> bool:
    """Send active alerts to a configured webhook URL without crashing on delivery errors."""
    if not webhook_url or not alerts:
        return False
    try:
        resp = requests.post(
            webhook_url,
            json={"source": "aureka-ingestion", "alerts": alerts},
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except requests.exceptions.RequestException as exc:
        print(f"Warning: failed to dispatch ingestion alert webhook: {exc}", flush=True)
        return False
