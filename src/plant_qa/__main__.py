"""python -m plant_qa:启动 Web 应用(uvicorn)。"""

import uvicorn

from plant_qa.web.app import app


def main():
    uvicorn.run(app, host="127.0.0.1", port=7860)


if __name__ == "__main__":
    main()
