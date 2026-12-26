"""按项目根目录加载 scripts/*.py,供包内服务复用运维脚本(不依赖工作目录)。"""

import importlib.util
import os

from . import config as cfg

_CACHE = {}


def load_script(name):
    if name in _CACHE:
        return _CACHE[name]
    path = os.path.join(cfg.BASE_DIR, "scripts", name + ".py")
    spec = importlib.util.spec_from_file_location(f"plant_qa._scripts_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _CACHE[name] = mod
    return mod
