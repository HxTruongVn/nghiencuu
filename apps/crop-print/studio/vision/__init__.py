"""HxVision: local model contracts and inference. No GUI or detector imports."""
from .registry import Model, Registry, read_manifest

__all__ = ["Model", "Registry", "read_manifest"]
