"""Read and change the store rules (currency, shipping fees, delivery days, cart limit).

Rules are kept in the store_config table. Reads are cached in memory for a
short time (``STORE_CONFIG_CACHE_SECONDS``) so most requests do not hit
DynamoDB. A change made on this server is visible at once; other servers
see it when their cache expires. Until an admin saves rules, built-in
defaults are used.
"""

import threading
import time
from decimal import Decimal

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.database import utc_now_iso
from app.core.exceptions import BadRequestError, ConflictError
from app.store_config import repository
from app.store_config.schemas import StoreRules, StoreRulesResponse, StoreRulesUpdate

RULE_FIELDS = list(StoreRules.model_fields)


class StoreRulesCache:
    """Keeps the latest store rules in memory for a short time."""

    def __init__(self):
        """Create an empty cache."""
        self.rules: StoreRulesResponse | None = None
        self.loaded_at = 0.0
        self.lock = threading.Lock()

    def get(self) -> StoreRulesResponse | None:
        """Return the cached rules if they are still fresh.

        Returns:
            StoreRulesResponse | None: The rules, or None when the cache is empty or old.
        """
        max_age = get_settings().store_config_cache_seconds
        with self.lock:
            if self.rules is not None and time.time() - self.loaded_at < max_age:
                return self.rules
        return None

    def put(self, rules: StoreRulesResponse) -> None:
        """Store fresh rules in the cache.

        Args:
            rules: The rules to cache.
        """
        with self.lock:
            self.rules = rules
            self.loaded_at = time.time()

    def clear(self) -> None:
        """Forget the cached rules."""
        with self.lock:
            self.rules = None
            self.loaded_at = 0.0


rules_cache = StoreRulesCache()


def build_rules_response(item: dict | None) -> StoreRulesResponse:
    """Turn a saved item (or nothing) into the rules model.

    Args:
        item: The saved rules item, or None to use the defaults.

    Returns:
        StoreRulesResponse: The rules.
    """
    if item is None:
        return StoreRulesResponse(**StoreRules().model_dump(), version=0)

    values = {}
    for field_name in RULE_FIELDS:
        if field_name in item:
            value = item[field_name]
            if isinstance(value, Decimal):
                value = float(value)
            values[field_name] = value
    return StoreRulesResponse(
        **values,
        version=int(item.get("version", 0)),
        updated_at=item.get("updated_at"),
        updated_by=item.get("updated_by"),
    )


def load_rules_from_database() -> StoreRulesResponse:
    """Read the rules from DynamoDB, skipping the cache.

    Returns:
        StoreRulesResponse: The current rules.
    """
    return build_rules_response(repository.find_store_rules())


def get_store_rules() -> StoreRulesResponse:
    """Return the current store rules, using the cache when it is fresh.

    Returns:
        StoreRulesResponse: The current rules.
    """
    cached = rules_cache.get()
    if cached is not None:
        return cached
    rules = load_rules_from_database()
    rules_cache.put(rules)
    return rules


def update_store_rules(data: StoreRulesUpdate, updated_by: str) -> StoreRulesResponse:
    """Change some store rules.

    Args:
        data: The rules to change, and optionally the version last read.
        updated_by: Id of the admin making the change.

    Returns:
        StoreRulesResponse: The rules after the change.

    Raises:
        ConflictError: If ``expected_version`` does not match, or another
            request saved at the same time.
        BadRequestError: If the combined rules are not valid.
    """
    changes = data.model_dump(exclude_unset=True)
    expected_version = changes.pop("expected_version", None)
    for field_name, value in changes.items():
        if value is None:
            raise BadRequestError(f"{field_name} cannot be empty.")

    current = load_rules_from_database()
    if expected_version is not None and expected_version != current.version:
        raise ConflictError(
            f"Store rules are at version {current.version}, not {expected_version}. Read them again and retry.",
            details={"current_version": current.version},
        )

    merged = current.model_dump(include=set(RULE_FIELDS))
    merged.update(changes)
    try:
        StoreRules(**merged)
    except ValidationError as error:
        errors = error.errors(include_url=False, include_context=False)
        raise BadRequestError("Store rules are not valid.", details={"errors": errors}) from error

    item = dict(merged)
    item["version"] = current.version + 1
    item["updated_at"] = utc_now_iso()
    item["updated_by"] = updated_by
    saved = repository.save_store_rules(item, current.version)

    rules = build_rules_response(saved)
    rules_cache.put(rules)
    return rules


def save_default_rules_if_missing() -> bool:
    """Write the built-in defaults to the table when no rules are saved yet.

    Returns:
        bool: True when defaults were written.
    """
    if repository.find_store_rules() is not None:
        return False
    item = StoreRules().model_dump()
    item["version"] = 1
    item["updated_at"] = utc_now_iso()
    item["updated_by"] = "seed"
    repository.save_store_rules(item, 0)
    rules_cache.clear()
    return True
