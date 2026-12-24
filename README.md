# 随访小助手 · 医疗 Agent Demo

一个可本地运行的小型医疗 Agent：把一段门诊病历或出院小结变成**结构化字段**，通过**可审计的工具调用**完成患者建档、病历落库与随访排期，并持久化到 **SQLite**，最后在随访看板里完成闭环。

![桌面端运行效果](screenshots/workflow.png)

> 仅用于 Agent 工程演示。示例姓名、手机号、病历均为虚构合成数据；系统不做诊断、不改动用药，也不真实发送短信或推送。

## 功能

- **病历字段抽取**：患者姓名、性别、年龄、电话、就诊日期、科室、诊断、用药、随访间隔、医嘱、警示症状、缺失字段。
- **双模式抽取**：`rule` 本地规则模式无需任何 API Key，开箱即用；`llm` 模式支持任意 OpenAI-compatible 的 `/chat/completions` 服务（需支持 JSON 输出与 Function Calling）。
- **真实工具调用**：`upsert_patient` → `save_record` → `create_followup_reminder`，每次调用的参数、返回、状态、耗时都写入 `tool_calls` 并在界面展示。
- **结构化输出**：输入验证、抽取结果、工具参数、API 响应全部经过 Pydantic 模型校验。
- **SQLite 持久化**：患者、病历、随访提醒、Agent 运行记录、工具调用轨迹共 5 张表，WAL 模式，重启后数据仍在。
- **幂等与去重**：同一份文本重复提交会返回已有运行结果，不会重复建患者、重复存病历或重复排期。
- **信息不全时不乱猜**：原文未写随访时间时不自动创建提醒，进入「待人工排期」；未提及的字段展示为缺失/待补充。
- **随访看板**：待随访、逾期、已完成筛选，标记完成/重新打开，载入示例数据。
- **一遍完整回放**：界面可查看结构化字段、原始 JSON 结果与每一步工具调用参数/返回。

## 快速开始

要求 Python 3.9+（本机验证环境为 Python 3.9）。在 PowerShell 中执行：

```powershell
cd D:\1\workkk\medfollow_demo
python -m pip install -r requirements.txt
python run.py --seed
```

打开 <http://127.0.0.1:8000>。`--seed` 会幂等载入 4 份虚构演示病历；不加也可以从页面「载入示例数据」。接口文档在 <http://127.0.0.1:8000/docs>。

端口被占用时可换端口：`python run.py --port 8010 --seed`。没有 `data/medfollow.db` 时首次启动会自动建库建表。

## 推荐演示路径

1. 选择「内分泌科 · 2 型糖尿病」，点击 **运行 Agent**：右侧展示摘要、结构化字段、原始 JSON 与 4 步工具轨迹，看板新增一条待随访。
2. 再点一次 **运行 Agent**：提示去重，患者数、病历数、提醒数均不增加。
3. 选择「信息不全 · 待人工排期」运行：未写复诊时间，不生成提醒，出现在「待人工排期」。
4. 选择「心内科 · 不稳定型心绞痛」运行：展示含急诊警示的新患者，提醒到期日为 `2026-12-30`。
5. 在随访看板切换「全部 / 待随访 / 已逾期 / 已完成」，对提醒执行完成、重新打开，刷新页面确认结果仍在。

## 工作流

```mermaid
flowchart LR
    A["病历文本<br/>8–5000 字符"] --> B{"运行模式"}
    B -->|"rule 本地规则"| C["确定性抽取<br/>extract_record"]
    B -->|"llm 增强"| D["LLM JSON 抽取<br/>Pydantic 校验"]
    C --> E["Agent 编排 / 工具调用"]
    D --> E
    E --> F["1. upsert_patient<br/>建档或合并患者"]
    F --> G["2. save_record<br/>病历落库"]
    G --> H{"原文有明确<br/>随访间隔?"}
    H -->|"是"| I["3. create_followup_reminder<br/>生成随访提醒"]
    H -->|"否"| J["待人工排期<br/>不自动排期"]
    I --> K["结构化 AgentResult<br/>+ 工具轨迹 + SQLite 留痕"]
    J --> K
```

工具不是模型编造的字符串：它们是 `medfollow/tools.py` 中真实执行的 Python 函数，入参由 Pydantic 校验后直接写 SQLite，并在同一事务中记录 `tool_calls`。LLM 模式下编排器强制使用白名单工具名、校验参数并支持重试，模型不能执行任意 SQL。

| 工具 | 作用 | 是否写库 |
| --- | --- | --- |
| `extract_fields` | 记录抽取阶段及结构化结果（轨迹步骤） | 只记录轨迹 |
| `upsert_patient` | 按姓名 + 手机号匹配，建档或合并患者 | 是 |
| `save_record` | 保存一条就诊/病历记录 | 是 |
| `create_followup_reminder` | 按随访间隔计算 `due_date` 并创建提醒；仅当抽取到明确随访天数 | 是 |

### 规则模式与 LLM 模式

- **规则模式**完全离线、结果确定，用于零配置演示与测试；覆盖常见中文病历表达（如 `2周后`、`1个月后复诊`、`术后7天门诊拆线`）。
- **LLM 模式**在配置 API Key 后可选：先以严格 JSON Schema 抽取，再由编排器经 Function Calling 调用同一组工具，最后生成面向患者管理人员的摘要。无 Key 时前端禁用该选项；直接调用 API 传 `mode: "llm"` 会返回 `503`。

## 项目结构

```text
medfollow_demo/
├── run.py                     # 启动入口：--host / --port / --seed
├── requirements.txt
├── .env.example
├── medfollow/
│   ├── config.py              # .env 读取与配置
│   ├── database.py            # SQLite 连接、建表与事务
│   ├── schemas.py             # Pydantic 请求/响应/抽取模型
│   ├── samples.py             # 5 份虚构示例病历
│   ├── extractor.py           # 本地规则字段抽取
│   ├── llm.py                 # OpenAI-compatible 抽取/Function Calling 编排
│   ├── repository.py          # 患者/病历/提醒/运行轨迹的数据访问
│   ├── tools.py               # 真实可调用工具与工具账本
│   ├── service.py             # AgentService：编排、幂等、看板、种子数据
│   ├── api.py                 # FastAPI 路由与静态资源挂载
│   └── static/                # 单页前端（HTML / CSS / 原生 JS）
├── tests/                     # 24 个 unittest 自动化测试
├── data/medfollow.db          # 本地 SQLite（运行时生成）
└── screenshots/               # 桌面运行态、移动端适配截图
```

## 配置 LLM（可选）

复制 `.env.example` 为 `.env` 并填写：

```dotenv
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
# 可选：自定义 SQLite 位置；相对路径相对于项目根目录
# MEDFOLLOW_DB=data/medfollow.db
```

也支持环境变量 `MEDFOLLOW_LLM_API_KEY`、`MEDFOLLOW_LLM_BASE_URL`、`MEDFOLLOW_LLM_MODEL`；已存在的环境变量优先于 `.env`。不填 Key 时保持规则模式即可完整离线运行。

## API 一览

交互式文档：`/docs`（Swagger UI）或 `/openapi.json`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 服务状态、LLM 是否已配置及模型名 |
| `GET` | `/api/samples` | 示例病历列表与服务器当天日期 |
| `POST` | `/api/agent/run` | 运行 Agent：`{"text": "病历文本", "mode": "rule" \| "llm"}` |
| `GET` | `/api/dashboard` | 统计、随访提醒列表、待人工排期列表 |
| `POST` | `/api/reminders/{id}/complete` | 将提醒标记为已完成 |
| `POST` | `/api/reminders/{id}/reopen` | 重新打开已完成提醒 |
| `POST` | `/api/demo/seed` | 幂等载入 4 份演示病历，返回新建/跳过数量与看板 |

`text` 去除首尾空白后长度需为 **8–5000 字符**，否则返回 `422`。错误码约定：`422` 输入不合法，`503` LLM 未配置，`502` LLM 服务或工具调用失败，`404` 提醒不存在。

`POST /api/agent/run` 返回的 `AgentResult` 主要字段：

| 字段 | 含义 |
| --- | --- |
| `run_id`、`mode`、`engine`、`deduplicated` | 运行编号、模式、实际引擎、是否为重复提交命中 |
| `extraction` | 完整结构化抽取（`RecordExtraction`） |
| `patient`、`record_id`、`reminder` | 落库后的患者、病历编号、提醒（可能为 `null`） |
| `final_message` | 面向管理人员的中文摘要（含“模拟站内提醒，未真实发送”） |
| `trace` | 每一步的 `tool_name`、`arguments`、`result`、`status`、`duration_ms` |

调用示例：

```bash
curl -s http://127.0.0.1:8000/api/agent/run \
  -H "Content-Type: application/json" \
  -d '{"text":"患者张伟，男，52岁，手机13800001234。2026-12-20就诊于内分泌科，诊断：2型糖尿病。2周后复查糖化血红蛋白。","mode":"rule"}'
```

查看 SQLite 中的工具留痕：

```powershell
python -c "import sqlite3; c=sqlite3.connect('data/medfollow.db'); print(c.execute('select tool_name, status from tool_calls order by id desc limit 4').fetchall())"
```

## 数据模型

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| `patients` | `name, gender, age, phone` | 患者主档，姓名与手机号建有索引 |
| `records` | `patient_id, visit_date, department, diagnosis, medications_json, follow_up_days, instructions_json, red_flags_json, source_text, input_hash` | 一次就诊/一份病历的结构化结果与原文 |
| `reminders` | `patient_id, record_id, title, due_date, status(pending/done), priority(normal/high), completed_at` | 随访提醒，仅有明确随访间隔时创建 |
| `agent_runs` | `input_text, input_hash UNIQUE, mode, engine, extraction_json, final_message, result_json, patient_id, record_id, reminder_id` | Agent 运行存档；`input_hash` 即 SHA-256 幂等键 |
| `tool_calls` | `run_id, step_no, tool_name, arguments_json, result_json, status, duration_ms` | 工具调用账本，用于审计与界面回放 |

每次写入使用独立连接与事务，SQLite 开启 WAL、外键和 5 秒 busy timeout；同一进程内的 Agent 运行由服务层可重入锁串行化，避免并发写冲突和重复排期。

## 测试与验证

```powershell
python -m unittest discover -s tests
```

当前 24 个测试全部通过，覆盖：

- `tests/test_extractor.py`：示例病历、随访间隔换算、缺失手机号/日期、无明确随访时间、不把“不适随诊”误排期、警示症状与医嘱。
- `tests/test_agent_service.py`：规则模式落库、重复提交幂等、信息不全不建提醒、完成/重开、种子数据幂等、假 LLM 的工具调用编排、LLM 不可用与工具失败回滚、工具轨迹与结构化结果。
- `tests/test_api.py`：HTTP 状态码、输入校验、看板、提醒完成/重开、示例种子、LLM 未配置 `503`、前端页面加载。

此外使用本机 Edge 无头浏览器 + Chrome DevTools Protocol 对真实页面做过一遍点击级冒烟测试：初始渲染、载入 5 个示例、运行并断言结果与 4 步轨迹、重复提交去重、JSON/字段切换、筛选、示例种子、完成/重开提醒、非法输入提示、信息不全样本、心绞痛样本、刷新后状态保留、390px 移动端无横向滚动，全程无 JS 异常。当前 `screenshots/workflow.png`、`screenshots/mobile.png` 即该轮测试生成，`screenshots/home.png` 为初始空状态。

## 演示数据与重置

本机演示目录中的 `data/medfollow.db` 是 UI 冒烟测试后的虚构演示数据（以 2026-12-24 为“今天”）：5 位患者、4 条提醒（3 条待随访、1 条已完成）、1 份待人工排期病历，另有 5 条运行记录，打开页面即可看到完整看板。`data/` 和 `*.db` 已写入 `.gitignore`，**数据库不随 Git 仓库提交**；从 GitHub 克隆后首次运行 `python run.py --seed` 即可生成同样的演示看板（截图中的运行态）。重置方法：先停止服务，删除 `data/medfollow.db`（以及同目录下可能存在的 `medfollow.db-wal`、`medfollow.db-shm`），再运行 `python run.py --seed` 或直接 `python run.py` 从空看板开始。

## 设计边界与已知限制

- **Demo 定位**：不做诊断、不调整处方，只是从原文抽取与排期。真实医疗场景需要资质、合规和人工审核流程，且不应直接照搬本示例的默认配置。
- **LLM 路径验证范围**：真实 LLM 路径的代码（JSON 抽取、Function Calling、工具参数校验、重试与错误码）已实现，并通过内置 `FakeLLM` 单元测试；本机没有 API Key，**未对真实模型服务做在线联调**，不同兼容网关的 JSON/工具调用表现可能不同。
- **规则抽取的覆盖**：本地规则面向演示病历的常见中文表达，对复杂句式、否定表达、多诊断/多用药长文本的覆盖有限；生产应结合 LLM 或人工复核与更完整评测。
- **提醒是站内待办**：不接短信/微信/电话，不做定时外呼；所谓“逾期”只是 `due_date` 早于服务器当天的待随访项。
- **单机演示**：没有登录、角色权限、多租户与审计签名，服务默认只监听 `127.0.0.1`；仅 SQLite 单文件持久化，不是高可用部署方案。
- **数据全部本地且为虚构**：请勿把真实患者身份信息录入演示实例。
