"""Pluggable object storage for attachments, exports and large artifacts."""
from vira.execution.storage.service import get_backend, put, get_record, read, delete, list_objects

__all__ = ["get_backend", "put", "get_record", "read", "delete", "list_objects"]
