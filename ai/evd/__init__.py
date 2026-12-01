"""Emergency vehicle detection core: the pulse, not the picture."""
from .config import load_config
from .pipeline import Pipeline
from .types import Detection, FrameResult, VehicleResult

__all__ = ["Detection", "FrameResult", "Pipeline", "VehicleResult", "load_config"]
