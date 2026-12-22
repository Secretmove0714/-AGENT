"""Identity shared by the workbench, proposal agents and inventory executor."""
from contextvars import ContextVar
from hashlib import sha256
from uuid import uuid4

repeat_authorization = ContextVar("repeat_authorization", default=("", ""))
inventory_expectation = ContextVar("inventory_expectation", default=None)
request_key = ContextVar("request_key", default="")


def approval_id(key=None):
    key = request_key.get() if key is None else key
    suffix = sha256(key.encode()).hexdigest()[:32] if key else uuid4().hex[:8]
    return "AP" + suffix.upper()
