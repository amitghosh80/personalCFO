"""Regression tests for expense_categorizer rule matching (AMI feedback)."""
from app.services.expense_categorizer import (
    categorize_expense,
    is_delivery_order,
    subscription_service_type,
)


def test_seattle_merchants_dont_false_match_att_phone_rule():
    """'SEATTLE' contains the substring 'att'; the AT&T phone rule must not
    match on that substring alone."""
    assert categorize_expense("CRICKET CAFE SEATTLE WA") == ("food_and_drink", "coffee", "rule")
    assert categorize_expense("STARBUCKS #12345 SEATTLE WA") == ("food_and_drink", "coffee", "rule")
    assert categorize_expense("SEA AIRPORT PARKING SEATTLE WA") == ("transportation", "parking_tolls", "rule")


def test_att_still_matches_phone_utilities():
    assert categorize_expense("AT&T PAYMENT ONLINE") == ("utilities", "phone", "rule")
    assert categorize_expense("ATT*BILL PAYMENT") == ("utilities", "phone", "rule")


def test_pandora_jewelry_retail_purchase_not_tagged_as_subscription():
    """A one-time in-person tap-to-pay purchase (long terminal ID after the
    merchant name) is Pandora Jewelry, not the Pandora streaming subscription."""
    primary, sub, _ = categorize_expense("GglPay PANDORA 412500443 BANFF")
    assert (primary, sub) != ("subscriptions", "streaming")


def test_pandora_streaming_still_matches_subscription():
    assert categorize_expense("PANDORA MEDIA") == ("subscriptions", "streaming", "rule")
    assert categorize_expense("PANDORA.COM") == ("subscriptions", "streaming", "rule")


# ─── AMI-87: Uber Eats vs. rideshare (asterisk bug) ───────────────────────────

def test_uber_eats_with_asterisk_is_delivery_not_rideshare():
    """'UBER *EATS' broke the old rideshare negative lookahead because '\\s*eat'
    can't match through the literal asterisk."""
    assert categorize_expense("UBER *EATS") == ("food_and_drink", "restaurant", "rule")
    assert categorize_expense("UBER EATS") == ("food_and_drink", "restaurant", "rule")


def test_uber_trip_still_matches_rideshare():
    assert categorize_expense("UBER TRIP 8CD3F") == ("transportation", "rideshare", "rule")
    assert categorize_expense("UBER *TRIP 8CD3F") == ("transportation", "rideshare", "rule")


def test_is_delivery_order_guard():
    assert is_delivery_order("UBER *EATS") is True
    assert is_delivery_order("DOORDASH*ORDER") is True
    assert is_delivery_order("UBER TRIP 8CD3F") is False
    assert is_delivery_order("RANDOM RESTAURANT") is False


# ─── AMI-87: convenience stores ───────────────────────────────────────────────

def test_convenience_stores_get_their_own_subcategory():
    assert categorize_expense("7-ELEVEN 12345") == ("shopping", "convenience_store", "rule")
    assert categorize_expense("WAWA #456") == ("shopping", "convenience_store", "rule")


def test_gas_station_convenience_brands_still_categorize_as_gas():
    """Circle K / Speedway sell gas and snacks; they should stay 'gas', not get
    reclassified by the new convenience-store rule."""
    assert categorize_expense("CIRCLE K #123") == ("transportation", "gas", "rule")
    assert categorize_expense("SPEEDWAY #456") == ("transportation", "gas", "rule")


# ─── AMI-87: subscription service types ───────────────────────────────────────

def test_subscription_service_type_distinguishes_video_from_music():
    assert subscription_service_type("NETFLIX.COM") == "video"
    assert subscription_service_type("HULU 123 LLC") == "video"
    assert subscription_service_type("SPOTIFY USA") == "music"
    assert subscription_service_type("AUDIBLE*ADBX123") == "audiobooks"


def test_subscription_service_type_catches_cloud_storage_stored_as_software():
    assert subscription_service_type("APPLE.COM/BILL ICLOUD") == "cloud_storage"
    assert subscription_service_type("DROPBOX*ABC123") == "cloud_storage"


def test_subscription_service_type_excludes_bundles():
    """Amazon Prime and Apple One bundle multiple services into one price, so
    they can't be attributed a clean 'cancel one, save X' saving."""
    assert subscription_service_type("AMAZON PRIME*ABC123") is None
    assert subscription_service_type("APPLE.COM/BILL APPLE ONE") is None


def test_subscription_service_type_none_for_unrecognized_merchant():
    assert subscription_service_type("RANDOM MERCHANT LLC") is None
