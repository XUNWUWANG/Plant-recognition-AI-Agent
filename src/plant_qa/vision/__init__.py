"""视觉识别:大模型识图(vision.api)与本地 CV 识别(vision.local)。"""

from .api import classify_plant
from .local import classify_local

__all__ = ["classify_plant", "classify_local"]
