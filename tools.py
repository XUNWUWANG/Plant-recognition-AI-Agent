"""兼容转发壳(CR-006):新代码请直接依赖 llm / vision / advice。"""

from plant_qa.advice.service import plant_advice, plant_advice_offline
from plant_qa.vision.api import classify_plant
from plant_qa.vision.local import classify_local

__all__ = ["classify_plant", "classify_local",
           "plant_advice", "plant_advice_offline"]
