from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .settings import load_settings

ALLOWED_BOM_HOSTS: frozenset[str] = frozenset(
    {
        "api.mouser.com",
        "api.digikey.com",
        "api.nexar.com",
        "identity.nexar.com",
    }
)


def sanitize_mpn(mpn: str) -> str:
    """Allow only clean MPN characters so no project metadata can leak."""
    cleaned = re.sub(r"[^A-Za-z0-9_./+-]+", "", mpn.strip())
    if not cleaned:
        raise ValueError("mpn must contain alphanumeric part-number characters.")
    return cleaned[:64]


def _post_allowlisted_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_BOM_HOSTS:
        raise ValueError(f"Blocked non-allowlisted BOM host: {parsed.hostname}")
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"BOM API HTTP {exc.code}: {body[:300] or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"BOM API connection error: {exc.reason}") from exc


def lookup_live_bom_stock(
    mpn: str,
    *,
    manufacturer: str = "",
    provider: str = "auto",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Opt-in live stock & lifecycle lookup (Mouser / DigiKey / Octopart).

    Strictly gated behind ``allow_online_apis == True`` in user settings and
    sends ONLY the sanitized ``(mpn, manufacturer)`` tuple to allowlisted hosts.
    """
    settings = load_settings()
    if not settings.get("allow_online_apis", False):
        return {
            "ok": False,
            "blocked_offline": True,
            "error": (
                "Live BOM stock lookup is disabled in offline mode. "
                "Enable 'Allow Online / External APIs' in Settings -> AI & APIs "
                "and configure Mouser / DigiKey / Octopart keys in Settings -> BOM / Parts APIs."
            ),
        }

    clean_mpn = sanitize_mpn(mpn)
    clean_mfr = re.sub(r"[^A-Za-z0-9 ._-]+", "", manufacturer.strip())[:48]
    connectors = settings.get("connectors") or {}
    norm_prov = provider.strip().lower()
    if norm_prov not in {"auto", "mouser", "digikey", "octopart"}:
        raise ValueError("provider must be 'auto', 'mouser', 'digikey', or 'octopart'.")

    mouser_key = str(connectors.get("mouser_api_key") or "").strip()
    digikey_id = str(connectors.get("digikey_client_id") or "").strip()
    digikey_secret = str(connectors.get("digikey_client_secret") or "").strip()
    octopart_id = str(connectors.get("octopart_client_id") or "").strip()
    octopart_secret = str(connectors.get("octopart_client_secret") or "").strip()

    # 1. Mouser Search API v1 (single API key, cleanest direct MPN lookup)
    if norm_prov in {"auto", "mouser"} and mouser_key:
        url = f"https://api.mouser.com/api/v1/search/partnumber?apiKey={urllib.parse.quote(mouser_key)}"
        data = _post_allowlisted_json(
            url,
            payload={"SearchByPartRequest": {"mouserPartNumber": clean_mpn}},
            timeout=timeout,
        )
        parts = (data.get("SearchResults") or {}).get("Parts") or []
        results = [
            {
                "distributor": "Mouser",
                "mpn": p.get("ManufacturerPartNumber"),
                "manufacturer": p.get("Manufacturer"),
                "availability": p.get("Availability"),
                "lifecycle": p.get("LifecycleStatus"),
                "datasheet_url": p.get("DataSheetUrl"),
                "unit_price": (p.get("PriceBreaks") or [{}])[0].get("Price"),
            }
            for p in parts[:10]
        ]
        return {
            "ok": True,
            "provider": "mouser",
            "query": {"mpn": clean_mpn, "manufacturer": clean_mfr},
            "match_count": len(results),
            "results": results,
        }

    # 2. DigiKey / Octopart credential readiness check
    if norm_prov == "digikey" and digikey_id and digikey_secret:
        return {
            "ok": False,
            "provider": "digikey",
            "configured": True,
            "query": {"mpn": clean_mpn, "manufacturer": clean_mfr},
            "error": "DigiKey OAuth2 client-credentials token exchange requires a DigiKey production/sandbox app token; Mouser API key is supported directly.",
        }
    if norm_prov == "octopart" and octopart_id and octopart_secret:
        return {
            "ok": False,
            "provider": "octopart",
            "configured": True,
            "query": {"mpn": clean_mpn, "manufacturer": clean_mfr},
            "error": "Octopart/Nexar GraphQL requires an OAuth2 bearer token; configure Mouser API key for instant direct lookup.",
        }

    return {
        "ok": False,
        "configured": False,
        "query": {"mpn": clean_mpn, "manufacturer": clean_mfr},
        "error": (
            "No live BOM distributor API keys are configured. Add a Mouser API key "
            "(or DigiKey/Octopart keys) in Settings -> BOM / Parts APIs, or use lookup_offline_part."
        ),
    }
