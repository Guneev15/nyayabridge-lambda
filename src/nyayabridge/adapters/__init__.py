"""Portal adapter registry."""

from nyayabridge.adapters.base import BasePortalAdapter
from nyayabridge.adapters.ecourts import ECourtsAdapter
from nyayabridge.adapters.gst import GstPortalAdapter
from nyayabridge.adapters.nclt import NcltAdapter
from nyayabridge.config import BridgeConfig

ADAPTER_REGISTRY: dict[str, type[BasePortalAdapter]] = {
    "ecourts": ECourtsAdapter,
    "nclt": NcltAdapter,
    "gst": GstPortalAdapter,
}


def build_adapter(portal: str, config: BridgeConfig, **kwargs: object) -> BasePortalAdapter:
    """Instantiate a registered portal adapter by name."""
    cls = ADAPTER_REGISTRY.get(portal.lower())
    if cls is None:
        raise KeyError(f"Unsupported portal '{portal}'. Available: {sorted(ADAPTER_REGISTRY)}")
    return cls(config, **kwargs)  # type: ignore[arg-type]


__all__ = [
    "ADAPTER_REGISTRY",
    "BasePortalAdapter",
    "ECourtsAdapter",
    "GstPortalAdapter",
    "NcltAdapter",
    "build_adapter",
]
