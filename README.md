# 植物识别与养护问答系统

一个面向植物养护场景的 Web 系统:上传植物照片或直接提问,系统识别植物、检索本地养护知识库并生成养护建议;如果是花卉,还会附带花语。项目同时包含检索评测、本地 CV 模型训练脚本和完整的管理端。

- **技术栈**:Python 3.13、FastAPI + Jinja2 + 原生 JS、SQLite、DeepSeek 多模态 API、MobileNetV3(本地识别)、BM25 + Qwen3-Embedding 稠密向量检索
- **两条路线**:「大模型识别」联网调用 DeepSeek;「本地模型识别」全程离线、零 API
- **开发文档**:[任务书](docs/dev/任务书.md)(做什么/验收)、[架构说明](docs/dev/架构说明.md)(实现细节)、[变更记录](docs/dev/变更记录.md)(CR 历史)

## 界面预览

![识别问答页](screenshots/qa.png)

![管理端总览](screenshots/admin_dashboard.png)

## 一分钟看懂项目

```text
浏览器
 ├─ 用户端 /qa  上传照片 + 输入问题 → POST /api/qa
 │     └─ services/orchestrator.agent_handle
 │          ├─ 1. 识别(有图时):DeepSeek 多模态 或 本地 MobileNetV3 → 植物名
 │          ├─ 2. 检索本地知识库:BM25 / 稠密向量 / RRF 混合 + 路由与回退
 │          └─ 3. 生成养护建议(离线原文 或 LLM)→ Markdown → 保存到 qa_history
 ├─ 用户端 /diagnosis 上传病虫害照片 → 辅助诊断 → 保存到 diagnosis_record
 └─ 管理端 /admin/*  基础数据、评测题、知识库、消息公告、字典导入导出 → SQLite data/app.db
```

核心代码都在 `src/plant_qa/` 一个包里,`app.py` 只是启动入口;前端页面由 `web/` 里的 FastAPI 路由直接渲染 Jinja2 模板,不依赖 Node 或 CDN。

## 快速开始

### 1. 安装依赖

要求 Python 3.10+(开发环境 Python 3.13):

```bash
pip install -r requirements.txt
# 或者以可编辑包方式安装(与 pyproject.toml 同步,额外提供 plant_qa 命令)
pip install -e .
```

仅当需要运行 `scripts/thesis/` 下的开题报告脚本时,才需要额外安装 `python-docx`(见 `requirements.txt` 注释)。

### 2. 配置 API Key(可选)

只有「大模型识别」路线需要 API Key;本地路线、知识库检索、检索评测都可以离线运行。

```bash
# 复制 .env.example 为 .env,然后填入:
DEEPSEEK_API_KEY=sk-你的key
```

### 3. 启动

```bash
# 启动 Web 服务,浏览器打开 http://127.0.0.1:7860/login
python app.py
# 已执行 pip install -e . 时也可以:
python -m plant_qa
# Windows 离线启动(已缓存嵌入模型时推荐):
scripts\run_app.cmd
```

首次启动会自动创建 `data/app.db` 并导入 `kb/` 里的知识库种子。此时数据库里还没有任何账号,打开任意页面都会进入 `/setup` 首次设置页:填写管理员用户名(默认 `admin`,可改)和密码(至少 6 位)后自动创建管理员并进入管理端。也可以先手动运行 `python scripts/init_db.py`(它会直接创建 `admin` 并把随机初始密码打印在终端)。用户从 `/login`（可点「立即注册」自助注册）登录用户端,管理员从 `/admin/login` 登录管理端;登录后可在 `/admin/users` 管理用户,或到 `/account` 修改自己的密码。

> 嵌入模型默认 `Qwen/Qwen3-Embedding-0.6B`,首次运行会下载;国内网络可先 `set HF_ENDPOINT=https://hf-mirror.com`,下载完成后可设 `HF_HUB_OFFLINE=1` 离线启动。

## 页面与功能

| 端 | 路径 | 作用 |
|---|---|---|
| 公共 | `/setup` | 首次设置管理员(仅数据库无任何用户时可用,完成后不可再访问) |
| 公共 | `/login` | 用户端登录(仅普通用户账号;管理员账号请走 `/admin/login`) |
| 公共 | `/register` | 自助注册(用户名 + 密码 + 确认密码,显示名选填;注册成功自动登录) |
| 用户端 | `/` | 首页与功能入口 |
| 用户端 | `/qa` | 识别问答:上传照片(可不上传)+ 输入问题,选择大模型/本地路线,查看 Markdown 结果、复制、评分反馈 |
| 用户端 | `/diagnosis` | 病虫害辅助诊断:上传照片与描述,保存诊断记录 |
| 用户端 | `/history` | 我的问答历史 |
| 用户端 | `/messages` | 站内消息与系统公告 |
| 用户端 | `/account` | 账号信息与修改密码 |
| 管理端 | `/admin/login` | 管理端登录(仅管理员账号;普通用户请走 `/login`) |
| 管理端 | `/admin` | 总览:植物/片段/问答/用户统计、最新评测 |
| 管理端 | `/admin/plants` | 植物主数据与别名、病虫害库、养护模板 |
| 管理端 | `/admin/eval` | 评测题、相关性标注与评测看板 |
| 管理端 | `/admin/kb` | 知识文档上传、切片编辑/启停、重建索引 |
| 管理端 | `/admin/messages` | 发布公告、给指定用户发消息 |
| 管理端 | `/admin/users` | 用户管理:新建用户、重置密码、启用/禁用、改角色;下方可修改本人密码 |
| 管理端 | `/admin/data` | 数据字典、基础数据导出/导入 |

- 数据库里没有任何用户时,除 `/setup` 与 `/static/` 外的请求都 302 到 `/setup`
- 用户端未登录访问页面 → `/login?next=...`;管理端未登录访问 `/admin*` → `/admin/login?next=...`
- 严格隔离:普通用户访问 `/admin*` 返回 403;管理员访问用户端页面一律 302 回 `/admin`,调用用户端 API 返回 403
- 退出:用户端回 `/login`,管理端回 `/admin/login`
- 管理端写操作为 POST + 303 重定向;用户端交互通过 `fetch` 调用 JSON API
- 页面为响应式布局(≤768px 侧栏折叠),CSS/JS 全部本地文件,无外部 CDN

## 账号与用户管理

- **两个登录入口**:用户端 `/login` 只接受普通用户账号,管理端 `/admin/login` 只接受管理员账号,两页互相有切换链接;跨端登录会提示去对应入口
- **首次启动**:空库访问任何页面 → `/setup` 创建第一个管理员(自动登录进入 `/admin`);之后 `/setup` 永久失效
- **自助注册**:`/register` 填用户名(3–20 位字母/数字/下划线)+ 密码(至少 6 位)+ 确认密码,注册后角色固定为 `user` 并自动登录
- **用户管理**(管理员,`/admin/users`):查看用户列表;新建用户(可选角色);重置密码(无需原密码);启用/禁用;调整角色 `user` ↔ `admin`
- **管理员改自己的密码**:管理端「用户管理」页下方「修改我的密码」(原密码 + 新密码 + 确认);改后保留当前登录、踢掉其他会话
- **保护规则**:不能禁用/修改自己的账号与角色;不能禁用/降级最后一个启用的管理员;不硬删除用户(只禁用,保留其历史数据)
- **会话失效**:管理员重置密码或禁用后,该用户所有已登录会话立即失效;改角色下一次请求生效;用户在 `/account` 修改自己的密码会保留当前会话、踢掉该用户其他会话
- **脚本方式**:`python scripts/init_db.py` 仍可手动建库并创建默认 `admin`(打印随机初始密码);`init_db(create_admin=False)` 仅供应用首次建库使用

## 目录结构

```text
GraduationProject/
├── app.py                    薄入口:把 src/ 加入 sys.path 后启动 plant_qa.web
├── pyproject.toml            包元数据与依赖(与 requirements.txt 一致)
├── requirements.txt
├── src/plant_qa/             全部运行代码
│   ├── __main__.py           python -m plant_qa / plant-qa 命令入口
│   ├── config.py             全局配置:BASE_DIR(项目根)、API Key、模型、CV 路径
│   ├── llm.py                DeepSeek 客户端(懒加载,无 Key 只在调用时报错)
│   ├── auth/                 密码哈希(PBKDF2)、内存会话、登录与角色校验
│   ├── db/                   SQLite 连接/事务、问答记录、站内消息、公告
│   ├── services/             业务层
│   │   ├── orchestrator.py   问答编排:识别 → 检索/建议 → Markdown → 落库
│   │   ├── render.py         花语、置信度、建议渲染
│   │   ├── account.py        登录/改密/问答/历史/反馈等用户端业务函数
│   │   ├── base.py           植物、别名、病虫害、养护模板 CRUD
│   │   ├── eval.py           评测题 CRUD 与评测看板聚合
│   │   ├── kb.py             知识文档、切片管理、重建索引
│   │   ├── messages.py       消息与公告业务
│   │   ├── data.py           数据字典与基础数据导入导出
│   │   └── diagnosis.py      诊断记录与结果格式化
│   ├── retrieval/            检索子系统
│   │   ├── settings.py       嵌入模型、缓存路径、知识库与超参
│   │   ├── rag.py            分块、缓存、索引生命周期、检索入口
│   │   ├── retrievers.py     BM25 / Dense(Qwen3-Embedding)/ RRF 融合
│   │   ├── router.py         路由决策与回退判断(纯函数)
│   │   ├── kb_parse.py       知识库文本解析
│   │   └── eval.py           检索评测(P1 公平协议 / P2 原五组)
│   ├── vision/               识别:api(DeepSeek 多模态)/ local(本地 MobileNet)/ diagnosis(病虫害诊断)
│   ├── advice/               养护建议:检索 + LLM / 离线原文
│   └── web/                  FastAPI 应用、Jinja2 模板、本地 CSS/JS
├── scripts/
│   ├── init_db.py            初始化数据库:建表 + 导入 kb/ + 预置字典(手动运行会创建 admin)
│   ├── export_chunks.py      从数据库导出 models/cache/chunks.json
│   ├── import_kb_doc.py      导入新的 txt/md 知识文档
│   ├── import_eval.py        把 data/eval/*.jsonl 评测题导入数据库
│   ├── migrate_eval_db.py    把旧 results/retrieval/eval.db 结果迁入 app.db
│   ├── export_data.py / import_data.py   基础数据 JSON/CSV 导出与导入(支持 --dry-run)
│   ├── build_eval.py         生成评测题候选、盲题校验/审计
│   ├── cv/                   train.py(训练)、compare.py(本地 vs 大模型对比)、download_images.py(采图)
│   ├── thesis/               开题报告 docx 与评测图生成脚本
│   └── run_app.cmd           Windows 离线启动
├── tests/                    unittest 单元测试与 Web 路由冒烟(67 项)
├── kb/                       植物养护知识库文本(20 种植物 × 7 小节 = 140 片段)
├── models/                   best.pt、classes.json、训练历史;cache/ 为可重建缓存(不提交)
├── data/                     schema.sql、eval/ 评测集;app.db 与 exports/ 为生成物(不提交)
├── results/                  cv/(本地 vs 大模型对比) + retrieval/(检索评测产物与旧 eval.db 备份)
├── docs/                     dev/(任务书、架构、变更记录) + thesis/(论文材料)
└── screenshots/              新前端截图(含用户端/管理端登录页)
```

## 数据库

- 位置:`data/app.db`(SQLite,默认忽略提交;测试通过 `APP_DB_PATH` 使用临时库)
- 表结构:`data/schema.sql`,共 19 张表,按用途分组:
  - 知识库:`plant`、`plant_alias`、`knowledge_doc`、`knowledge_chunk`、`dict_item`
  - 评测:`eval_case`、`eval_relevance`、`eval_run`、`case_result`、`route_trace`
  - 用户与问答:`user`、`qa_history`、`feedback`
  - 诊断与养护:`diagnosis_record`、`pest_disease`、`pest_disease_plant`、`care_template`
  - 站内通知:`message`、`announcement`
- 检索缓存 `models/cache/chunks.json` 由数据库导出(`scripts/export_chunks.py`),在管理端 `/admin/kb` 修改文档/切片后点「重建索引」即可同步

## 检索子系统

- **输入**:照片、问题或两者组合;路由根据查询中是否含植物名/别名/症状词,选择 BM25、稠密向量或 RRF 混合检索
- **回退与闸门**:BM25 覆盖度 < 0.5 或 Dense 余弦 < 0.4 时改跑混合检索;Top-1 覆盖度 ≥ 0.5 或余弦 ≥ 0.55 视为命中,否则走「知识库暂无相关内容」提示
- **实体约束**:问题或识别结果含植物名/别名/学名时,只在该植物的小节内排序
- **超参**:见 `src/plant_qa/retrieval/settings.py`(`TOP_K=5`、`FUSE_TOP_N=10`、`RRF_K=60` 等)
- **评测**:`python -m plant_qa.retrieval.eval` 五组基线 + 公平消融(P1 主表 / P2 原行为),评测打分零 API;产物在 `results/retrieval/`
- **实测口径(120 题,P1)**:`dense+filter` 点估计最高,Top-1 / Recall@5 / MRR = 0.700 / 0.950 / 0.836;`adaptive` 与它的质量差 CI 跨 0,但均值延迟更低(605ms vs 810ms)——**路由不提升质量,主要价值是降低均值延迟**
- **盲题(60 条无植物名可答题)**:`adaptive` 与最佳无过滤基线 `hybrid` 等价,保留现有路由规则
- 详细结论与复现命令见 `docs/dev/变更记录.md` 与 `results/retrieval/` 下的表格

## 常用脚本

```bash
# 数据库与知识库
python scripts/init_db.py                 # 建表 + 导入 kb/ + 创建 admin(已有数据则跳过)
python scripts/init_db.py --force         # 重新从 kb/ 文本导入知识库三表
python scripts/export_chunks.py           # 数据库 → models/cache/chunks.json
python scripts/import_kb_doc.py --file path/to/doc.txt
python scripts/import_eval.py             # data/eval/*.jsonl → 评测题表
python scripts/migrate_eval_db.py         # 旧 results/retrieval/eval.db → app.db

# 基础数据导入导出 / 评测题候选
python scripts/export_data.py --what plants --format json --out plants.json
python scripts/import_data.py --what plants --file plants.json --dry-run
python scripts/build_eval.py --blind-check

# 检索评测与知识库统计
python -m plant_qa.retrieval.eval                        # 全部配置
python -m plant_qa.retrieval.eval --configs bm25,dense   # 只跑指定组
python -m plant_qa.retrieval.rag --stats                 # 分块统计
python -m plant_qa.retrieval.rag --rebuild               # 重建 chunks 与向量缓存

# 本地 CV 模型
python scripts/cv/train.py --mode frozen   # 冻结骨干 + 早停(最终采用)
python scripts/cv/train.py --mode full     # 全参数微调
python scripts/cv/compare.py               # 本地模型 vs 大模型 → results/cv/对比表.md
python scripts/cv/download_images.py "绿萝" 40

# 测试(离线环境变量可避免联网校验模型)
python -m unittest discover -s tests
```

## 配置项

| 位置 | 变量 | 说明 |
|---|---|---|
| `.env` | `DEEPSEEK_API_KEY` | DeepSeek API Key;只需大模型路线 |
| 环境变量 | `HF_ENDPOINT` | HuggingFace 镜像,如 `https://hf-mirror.com` |
| 环境变量 | `HF_HUB_OFFLINE` | 设为 `1` 时完全离线加载已缓存模型 |
| 环境变量 | `APP_DB_PATH` | 覆盖应用数据库路径(测试/临时库用) |
| `src/plant_qa/config.py` | `BASE_URL` / `MODEL` | DeepSeek 接口地址与多模态模型名 |
| `src/plant_qa/retrieval/settings.py` | 检索超参 | `TOP_K`、`FUSE_TOP_N`、`RRF_K`、回退/闸门阈值、嵌入模型名 |

## 数据集与模型

- **训练数据**:20 类、共 763 张植物图片,体积较大未随仓库提供;可用 `scripts/cv/download_images.py "关键词" 张数` 重新采集到 `data/<类名>/`,或向作者索取
- **测试集**:`test_set/` 未随仓库提供,`scripts/cv/compare.py` 需要自行放图(文件名即真实类别)
- **本地模型**:`models/best.pt`(冻结骨干 MobileNetV3-small),配合 `models/classes.json`;`models/hist_*.json` 为三种训练策略的逐轮记录
- **评测集**:`data/eval/eval_queries.jsonl`(120 题主集)、`blind_queries.jsonl`(盲题 90 条:60 可答 + 30 库外)、`eval_candidates.jsonl`(候选题,已人工改写)
- **结果产物**:`results/retrieval/` 下已产出对比表、错误案例、阈值敏感性、延迟对比、库外问题表、盲症状对比表等;`results/cv/对比表.md` 为 CV 双路线对比

> 数据来源说明:本项目所用植物图片均通过搜索引擎公开图片批量采集,仅用于课程实践与学习研究,版权归原作者所有;若涉及侵权请联系删除。

## 开发文档

| 文件 | 内容 |
|---|---|
| [docs/dev/任务书.md](docs/dev/任务书.md) | 需求范围、功能/数据/评测契约、验收标准、红线 |
| [docs/dev/架构说明.md](docs/dev/架构说明.md) | 模块职责、公共接口、依赖方向、CLI、数据生命周期 |
| [docs/dev/变更记录.md](docs/dev/变更记录.md) | CR 索引与完成状态 |
| [docs/dev/changes/](docs/dev/changes/) | 每个 CR 的原因、方案、验收与执行记录 |
| `docs/thesis/` | 开题报告、论文素材与图表 |

## 许可

本项目代码采用 MIT 许可证,详见 [LICENSE](LICENSE)。
