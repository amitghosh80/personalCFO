"""Automated current-home-value lookups via RentCast (https://rentcast.io).

RentCast is used because there is no free, officially-sanctioned Zillow
Zestimate or Redfin Estimate API as of 2026 — Zillow's Zestimate API requires
MLS/enterprise approval and Redfin exposes no public endpoint at all.
RentCast's free developer tier (50 calls/month) is enough for a user checking
their own home's value occasionally.

Empty RENTCAST_API_KEY disables this feature — manual value entry always
works regardless, same empty-key-disables convention as email.py/linear."""
import logging

import httpx

from ..config import get_settings

logger = logging.getLogger("personalcfo.home_value")

RENTCAST_AVM_URL = "https://api.rentcast.io/v1/avm/value"


def is_configured() -> bool:
    return bool(get_settings().rentcast_api_key)


def fetch_automated_estimate(address: str) -> dict:
    """Returns {"value": float}. Raises RuntimeError if RentCast isn't
    configured, or httpx.HTTPError if the request itself fails — callers
    translate both into an HTTP response."""
    settings = get_settings()
    if not settings.rentcast_api_key:
        raise RuntimeError("RENTCAST_API_KEY is not set")

    response = httpx.get(
        RENTCAST_AVM_URL,
        headers={"X-Api-Key": settings.rentcast_api_key},
        params={"address": address},
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()

    price = data.get("price")
    if price is None:
        raise RuntimeError("RentCast returned no value estimate for this address")

    return {"value": float(price)}
