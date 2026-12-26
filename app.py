"""启动入口:FastAPI 多页面应用(CR-025)。

旧 Gradio 界面在阶段三移除前仍保留在 plant/ui.py;入口统一走 web.app。
"""

import uvicorn

from web.app import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7860)
