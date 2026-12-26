"""启动入口:薄壳,把 src 加入 sys.path 后启动 plant_qa.web(FastAPI)。

免安装可直接 `python app.py`;也可 `pip install -e .` 后 `python -m plant_qa`。
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from plant_qa.web.app import app  # noqa: E402

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=7860)
