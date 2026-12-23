# 大学生创新创业项目管理系统

> 广州城市理工学院 · 计算机工程学院 · 软件工程实践 第 7 组课程项目

面向高校“大学生创新创业训练计划”的全流程多端线上协作管理系统，覆盖**学生实名注册与立项申报 → 组队邀请 → 指导教师评审 → 学院立项终审 → 过程台账（进度 / 并发防超支经费）→ 结题验收归档**全链路，内置 **AI 申报体检与政策答疑（Okapi BM25 轻量 RAG 锚定 + 探测/生成双超时三级降级 + 置信度门控选择性拒答 + 来源如实标注）**、**电脑端高校教务稳重界面体系**与**手动触发页面上下文导览（顶栏「? 帮助」）**。

全站静态资源 100% 自托管、零外部 CDN 依赖，既支持校园内网独立部署供学生、导师、管理员三端协同，也支持答辩现场本地免外网稳定演示。

---

## 技术栈与学术方法支撑

| 层次 | 选型与实现口径 |
| ---- | -------------- |
| 语言 | Python ≥ 3.11（答辩环境实测 Python 3.11.6） |
| Web | Flask 3.1.3（Jinja2 模板 + Session 会话鉴权 + RBAC 角色访问控制） |
| 数据 | SQLite 3（`sqlite3` 标准库，11 张表 14 个索引，关键写流程通过 `BEGIN IMMEDIATE` 写锁串行化） |
| 附件 | 仅 Python 标准库离线生成中文演示 PDF（`demo_pdf.py` + `SEED_PROJECTS` 单一数据源；旧预置文件经 SHA-256 严格签名匹配后先备份 `.bak` 再原子升级，绝不覆盖用户上传/替换文件） |
| 安全 | Werkzeug `scrypt` 加盐哈希 + 角色/数据级权限隔离 + `DACHUANG_DEMO` 演示模式开关 |
| 测试 | `pytest 9.2.0`：原验收测试套件 21 项（`tests/test_acceptance.py`，`TC-01` ~ `TC-21`，亦为当前 Git 最新提交 `bc3c537` 所含测试范围）；本地加固版全量回归套件 6 个文件共 75 项（全部使用独立临时库运行：仅在本地加固版源码目录 `dachuang_system/` 且不带外层启动器时通过过滤命令可跑 69 项，含外层 `一键启动系统.bat` 的整套源码在 Windows 下可跑通全部 75 项；注：`软件工程.zip` 仅含课程文档材料，不含源码与启动器） |
| AI | 在线 OpenAI 兼容接口（6s 超时）→ 本地/内网 Ollama（探测挂起约 2s 快速回落，生成阶段无响应 13s 超时，剥离 `<think>`）→ 内置知识库 / 内置表单规则（19 条 4 分类 FAQ，BM25+CharBigram 混合检索与 τ=2.8 前置门控，仅用 `urllib`/`math` 标准库，绝不将规则结果伪装成模型输出） |
| 前端 | 原生 HTML / CSS / JavaScript + 内联 SVG（零外部 CDN/字体引用，满足 WCAG 2.1 AA 对比度与无障碍标准，电脑端高校教务稳重风格，白顶栏深紫 `#6B2190` 标识，弱化文本 `--muted-2: #596273`） |
| 部署 | 支持本地/校园内网直启与标准 WSGI / Vercel Serverless（`wsgi.py` + `pyproject.toml`） |

### 核心方法与权威期刊依据（7 篇大创主业务 + 3 篇 AI 辅助）

- **解析式量规驱动的 AI 申报体检与本机开源隐私预审**：`ai_assistant.py` 融合解析式评分量规（立项背景、研究目标、技术方案、创新特色、预期成果 5 维覆盖度）与 6 项确定性规范，并将扣分项与缺失维度注入大模型 Prompt 生成针对性修改建议（Dai et al., *Computers & Education: AI*, 2024），同时支持内网/本机开源 Ollama 私有化评分润色以保护未发表选题隐私（Song et al., *IEEE Trans. Learning Technologies*, 2024）。申报页按钮采用中性文案「开始体检」「获取申报建议」，缺失量规项支持一键追加写作提纲至简介末尾并支持撤回回填，结果严格标注实际来源（在线大模型 / 本地大模型 / 内置表单规则）。
- **确定性五阶段状态机工作流、并发防超支、EVPM 经费健康度预警与教育数据看板**：`workflow.py` 与 `projects.py` 依据工作流控制模式实现五阶段状态流转、互斥审批、三角色无损撤回、结题双层不可变锁与 `audit_logs` 全程留痕（van der Aalst et al., *Distributed and Parallel Databases*, 2003）；写事务采用 SQLite `BEGIN IMMEDIATE`（`busy_timeout=30000ms`、冲突最多重试 8 次）在锁内重读状态/权限/余额防止并发超支（已通过 100 并发请求压测验证）；结合挣值计划偏差监控思想维护 `used + remaining == budget_total` 恒等式，按 60%（且进度 < 2 条触发「高消耗低进度预警」）、80%（「高执行率提醒」及详情/看板进度条预警色）、95%（「临近超支预警」）三级分层预警（Chen, Chen & Lin, *International Journal of Project Management*, 2016）；全校看板遵循「一屏感知」原则聚合 6 KPI、内联 SVG 类别柱状图、经费执行进度条、预警列表与五阶段管道轨道（Schwendimann et al., *IEEE Trans. Learning Technologies*, 2017）。
- **RBAC 权限控制与无障碍可用性治理**：基于三角色访问控制模型实现 403/401 隔离（Sandhu et al., *IEEE Computer*, 1996）；前端依据 WCAG 2.1 AA 与 Nielsen 可用性启发式完成全站对比度提升（`--muted-2: #596273` ≥ 4.5:1）、Design Token 统一收敛、字段级错误定位、`inert` 键盘焦点隔离与 ARIA 选项卡导航（Vera-Amaro & Rojano-Cáceres, *Information and Software Technology*, 2025）。
- **辅助模块 — 政策答疑轻量 RAG 与前置置信度门控**：采用 Okapi BM25（`k1=1.5, b=0.75`，内置中文高频疑问停用二元组过滤）+ 关键词 + 字符二元组 Jaccard 混合检索（`bm25*0.45 + keyword_hits*1.8 + jaccard*2.5 + bonus`，Robertson & Zaragoza, *FnTIR*, 2009），调用大模型前经置信度门控（`τ=2.8`）拦截知识边界外提问直接转「人工咨询指引」（Wen et al., *TACL*, 2025；答疑页不展示未核实联系方式明细），达标后召回 Top-3 校规条款（`RAG_CONTEXT_THRESHOLD=2.4`）事实锚定并走三级降级（Li et al., *Computers & Education: AI*, 2025）。

---

## 快速开始（区分单源码目录 / 克隆 Git 仓库与含外层启动器的整套源码）

> **仓库与交付包边界说明**：
> - Git 仓库根目录为 `dachuang_system/`（直接包含 `app.py`、`requirements.txt` 等源码）；外层 `一键启动系统.bat` 位于整套源码外层根目录，**不在** Git 仓库内。
> - 当前 Git 最新提交 `bc3c537` 尚未包含本轮本地未提交的答辩加固改动，仅含原验收测试 21 项（`tests/test_acceptance.py`）；全量 75 项（及过滤后 69 项）属于当前本地加固版源码目录的测试范围。
> - 课程提交压缩包 `软件工程.zip` **仅包含文档材料**（不含源码与 `一键启动系统.bat`）。

### 场景 A：仅克隆 Git 仓库或仅在本地源码目录（`dachuang_system/`，不带外层启动器）

进入包含 `app.py` 的仓库根目录执行：

```bash
# 1. 确认 Python 版本 >= 3.11
python --version

# 2. 安装精确锁定版本的依赖（离线环境可使用提前缓存的 wheel 包）
python -m pip install -r requirements.txt

# 3. （可选）手动初始化数据库；直接运行 app.py 也会自动幂等初始化
python db.py

# 4. 启动本地服务（默认监听 http://127.0.0.1:5000）
python app.py
```

### 场景 B：拿到含外层 `一键启动系统.bat` 的整套源码（外层目录 + `dachuang_system/`）

直接双击外层根目录的 **`一键启动系统.bat`** 即可：
- 启动器会自动切换至 `dachuang_system` 目录；
- 依次检查 Python 版本（必须 `>= 3.11`）、校验 `flask` 与 `sqlite3` 运行依赖（**不会**自动联网安装依赖；`pytest` 仅跑测试时需要，启动器不依赖 `pytest`）；
- 启动前检测 `127.0.0.1:5000` 端口是否被占用，若已占用则中止启动并输出占用 PID 及排查命令（`netstat -ano | findstr :5000` / `taskkill /PID <PID> /F`），不会误开浏览器；
- 启动子进程后，待确认**本次新进程**监听目标端口且 `GET /login` 返回 `2xx/3xx` 后，才自动打开默认浏览器访问 <http://127.0.0.1:5000>。

### 离线部署与新机无 Ollama 降级说明

- **依赖离线安装**：`requirements.txt` 已精确锁定全部运行依赖（`Flask==3.1.3`、`Werkzeug==3.1.9`、`Jinja2==3.1.6`、`MarkupSafe==3.0.4`、`itsdangerous==2.2.0`、`click==8.5.0`、`blinker==1.9.0`）与测试依赖（`pytest==9.2.0` 等，仅测试需要）。无外网环境可提前在联网机执行 `python -m pip download -r requirements.txt -d wheels`，在新机离线执行 `python -m pip install --no-index --find-links=wheels -r requirements.txt`。
- **新机未安装/未启动 Ollama**：在默认 `auto` 模式下，云端 API 未配置时会跳过；本地 Ollama 探测（`/api/tags` 与 `/models`，各 1 秒）挂起最多约 **2 秒**即快速判定不可用并自动回落至「内置知识库 / 内置表单规则」，若探测成功但生成阶段无响应则约 **13 秒**超时回落，全程零 500 报错并如实标注来源，不影响任何演示或业务操作。
- **常用环境变量**：
  - `DACHUANG_DB_PATH`：自定义 SQLite 数据库路径（默认 `data/dachuang.db`）。
  - `DACHUANG_SECRET_KEY`：生产/多实例部署会话签名密钥（未配置时本地自动使用进程级随机密钥）。
  - `DACHUANG_DEMO`：演示模式开关（默认 `1`：登录页展示演示账号一键填入区，忘记密码弹窗对默认占位联系方式标注「演示示例」；校内正式部署设为 `0` 即隐藏一键填入区及默认占位联系方式，管理员在系统设置中改为核实后的真实联系方式后自动在登录页弹窗与工作台联动展示）。
  - `DACHUANG_DEBUG`：Flask 调试器开关（默认 `0` 关闭）。

---

## 自动化测试与运行范围说明

所有测试均在独立临时 SQLite 数据库与临时上传目录运行，不会污染真实 `data/dachuang.db` 与 `uploads/`，也不触碰 5000 端口。

| 测试文件 | 用例数 | 覆盖范围 | 本地加固版 `dachuang_system/`（不带外层启动器） | 整套源码（含外层 `一键启动系统.bat`） |
| -------- | ------ | -------- | ----------------------------------------------- | ------------------------------------- |
| `tests/test_acceptance.py` | 21 | 原验收测试套件（`TC-01` ~ `TC-21`，1:1 对应阶段① 21 条验收标准；亦为 Git 最新提交 `bc3c537` 所含测试） | 是（21/21） | 是（21/21） |
| `tests/test_ai_resilience.py` | 8 | 三级降级、探测约 2s 快速回落、生成超时/空回复、来源诚实标注与答疑/体检回归 | 是（8/8） | 是（8/8） |
| `tests/test_defense_flow.py` | 5 | 跨角色答辩全闭环、旧版重复邀请、工作台跳转、编辑预算上限与建议仅复制回归 | 是（5/5） | 是（5/5） |
| `tests/test_project_regressions.py` | 15 | 组队权限与 5 人上限、拒绝释放名额、归档竞态锁、注册自动回填与附件事务回滚 | 是（15/15） | 是（15/15） |
| `tests/test_workflow_guards.py` | 11 | 空拒绝理由 400、超支精确差额拦截、写事务回滚、结题受限写 400 / 合法验收 302 / 归档重复验收 400 与 100 并发压测 | 是（11/11） | 是（11/11） |
| `tests/test_demo_startup.py` | 15 | 9 项中文演示 PDF 生成/渲染/安全升级测试 + **6 项启动器专项测试**（依赖外层 `一键启动系统.bat`） | 仅 9 项 PDF 用例 | 是（15/15） |
| **合计** | **75** | **原验收 21 项 + 54 项本地加固扩展专项回归** | **69 项（6 项被排除）** | **75 项（Windows）** |

- **三层测试范围说明（请勿混淆）**：
  1. **当前 Git 最新提交 `bc3c537`（仅克隆远端仓库、不含本地未提交加固改动）**：仅包含原验收套件 **21 项**（`python -m pytest -v tests/test_acceptance.py`），**不应预期远端克隆版已有 69 项**。
  2. **当前本地加固版源码目录（`dachuang_system/`，不带外层 `一键启动系统.bat`）**：
     ```bash
     # 运行原 21 项验收测试
     python -m pytest -v tests/test_acceptance.py

     # 运行不依赖外层一键启动器的全部 69 项测试（隔离实测：69 passed, 6 deselected）
     python -m pytest -v -k "not test_bat_ and not launcher"
     ```
     > 注：切勿简写为 `-k "not bat"`（会误排除含 `batch` 字样的 2 个用例导致仅跑 67 项）；`tests/test_demo_startup.py` 中涉及外层 `一键启动系统.bat` 的 6 项用例（`test_requirements_are_exactly_pinned_and_launcher_does_not_require_pytest` 在 Windows 下的启动器校验 + 5 项 `test_bat_*`）依赖外层目录的 `一键启动系统.bat`。
  3. **整套源码（含外层 `一键启动系统.bat`，Windows）**：
     ```bash
     # 在 dachuang_system 目录运行全量 75 项测试（实测 75 passed）
     python -m pytest -v
     ```
  > 另注：`软件工程.zip` 仅包含课程文档与答辩材料，不包含源码与 `一键启动系统.bat`。

---

## 核心业务规则与路由状态码约定

- **路由拦截状态码（严格对照源码）**：
  - 空/纯空白拒绝理由（`POST /projects/<pid>/approve`，`decision=reject`）：返回可读 HTML **400**（`_state_error`），不改状态、不写审计日志、不发站内通知。
  - 经费超支（`POST /projects/<pid>/expenses`）：在 `BEGIN IMMEDIATE` 写事务内重读余额，超支时写入 `flash` 精确差额提示（含本次金额、剩余余额与超支差额）并返回 **302** 重定向回项目详情页拦截，不入库、不改余额。
  - 非可编辑状态编辑项目（`GET/POST /projects/<pid>/edit`，非 `draft`/`returned`）：返回 `flash` 提示并 **302** 重定向回项目详情页拦截（并发编辑提交期间状态变更 `ProjectChanged` 返回可读 HTML **400**）。
  - 结题待验收（`final_submitted`）状态：`workflow.py` 下进度、经费、评审、撤回、审批、重复提交结题等**受限非法写路由**统一返回可读 HTML **400**，但管理员执行**合法结题验收**（`POST /projects/<pid>/final-review`，通过或退回）正常流转并返回 **302**。
  - 已结题归档（`completed`）状态：包括**归档后重复验收（`final_review`）在内的所有 `workflow.py` 写路由**及 `projects.py` 下 `completed`/`rejected` 状态的组队邀请与响应均返回可读 HTML **400**（项目编辑入口 `edit_project` 按非可编辑态返回 `flash` + **302** 拦截）。
- **组队规则**：仅项目负责人（学生）可凭 12 位学号邀请已注册学生，团队（含负责人与待确认邀请）上限 **5 人**；不可自邀或重复邀请；对方拒绝后自动释放名额；已结题或未通过项目锁定邀请；预置成员在实名注册或系统启动时经学号与姓名核验一致后自动关联 `user_id`。
- **预置中文演示 PDF**：由 `demo_pdf.py`（纯标准库 Type3 中文字形嵌入 + `STSong-Light` CID 兜底）严格按 `db.py` 的 `SEED_PROJECTS` 单一数据源离线生成（无旧版 4500 预算或英文自动生成字样）；升级旧预置 PDF 时仅对完整文件 SHA-256 严格匹配的旧文件先生成 `.bak` 备份再原子替换，绝不覆盖用户上传或替换的附件，也不会自动重置数据库。
- **手动页面帮助导览**：登录后的所有页面在首次访问时**不会**自动弹出引导层打断操作；点击顶栏「`? 帮助`」按钮可随时打开当前页面上下文分步导览（支持 `inert` 背景键盘隔离、指标舱碰撞避让与单击跳过）。

---

## 演示账号与预置数据

| 用户名 | 密码 | 角色 | 姓名 / 说明 |
| ------ | ---- | ---- | ----------- |
| `student1` | `123456` | student | 郑梓健（负责人，学号 `202501020001`） |
| `student2` | `123456` | student | 骆明皓（负责人，学号 `202501020002`） |
| `teacher1` | `123456` | teacher | 韩聪（指导教师） |
| `admin` | `admin123` | admin | 创新创业学院管理员 |

预置 2 份演示项目（均位于「2026年大学生创新创业训练计划」，单项上限 ¥10,000.00）：
1. **《基于大模型的校园二手书循环交易平台》**（创业训练项目，申请经费 ¥8,000.00，状态：待评审）：负责人郑梓健，已加入成员 **蔡坤**（`202501020004`），待确认成员陆明轩（`202501020007`）。
2. **《智慧农业大棚环境监测与预警系统》**（创新训练项目，批准经费 ¥6,400.00，状态：已立项）：负责人骆明皓，已加入成员王梓聪（`202501020003`）、蔡坤（`202501020004`），含 88 分导师评审、1 条阶段进度日志与 1 笔 ¥1,280.50 支出记录。

> 以上均为**课程演示账号**，默认监听 `127.0.0.1:5000`。正式校园内网或公网部署前请先修改全部账号密码、设置 `DACHUANG_DEMO=0` 与 `DACHUANG_SECRET_KEY`，并补充 CSRF 防护与登录限流。

---

## 目录结构

```text
dachuang_system/                # Git 仓库根目录（21 次正式提交 + 最新答辩加固回归改动）
├── app.py                      # 应用工厂：蓝图装配、上下文注入（DACHUANG_DEMO / 批次）、工作台与错误页
├── auth.py                     # 认证与权限：名册实名核验注册、预置成员自动绑定、改密、批量重置、CSV 导入
├── projects.py                 # 项目域：批次管理、OOXML 模板、申报/编辑/撤回、列表排序分页、组队与 EVPM 健康度
├── workflow.py                 # 流程域：BEGIN IMMEDIATE 写事务、导师评审、终审、并发防超支、结题锁定与看板 CSV
├── ai_assistant.py             # AI 域：Okapi BM25 轻量 RAG、6s/2s/13s 三级降级、5 维量规体检、τ=2.8 门控拒答
├── db.py                       # 数据层：11 张表、14 个索引、SEED_PROJECTS 单一数据源与演示 PDF 安全升级
├── demo_pdf.py                 # 离线中文演示 PDF 生成器（纯标准库 Type3 字形嵌入 / STSong-Light 兜底）
├── wsgi.py                     # WSGI / Vercel Serverless 部署入口
├── pyproject.toml              # 项目元数据与 WSGI entrypoint 配置
├── requirements.txt            # 精确锁定版本的运行依赖与测试依赖清单
├── README.md                   # 项目说明文档
├── static/
│   ├── css/style.css           # 高校教务稳重界面样式（Design Token 统一收敛、WCAG 2.1 AA 对比度）
│   ├── js/guide.js             # 顶栏「? 帮助」手动触发上下文导览引擎（首次不自动弹出、inert 防穿透）
│   ├── img/gcu_logo.png        # 广州城市理工学院校徽资源
│   └── templates/              # 标准申报书 .docx 模板（zipfile 手写 OOXML 生成）
├── templates/                  # Jinja2 页面模板（base / login / dashboard / projects / workflow / ai / admin）
├── tests/
│   ├── test_acceptance.py      # 原验收测试套件 21 项（TC-01 ~ TC-21）
│   ├── test_ai_resilience.py   # AI 降级、探测/生成超时与来源诚实标注专项测试（8 项）
│   ├── test_defense_flow.py    # 跨角色答辩完整闭环与页面交互回归测试（5 项）
│   ├── test_demo_startup.py    # 中文演示 PDF（9 项）与外层启动器（6 项）专项测试（共 15 项）
│   ├── test_project_regressions.py # 组队、竞态锁、回填与附件事务回归测试（15 项）
│   └── test_workflow_guards.py # 空拒理 400、超支差额、归档只读与 100 并发压测（11 项）
├── data/                       # SQLite 数据库目录（.db 不入库）
└── uploads/                    # 申报书与结题报告上传目录（不入库）
```

---

## 数据模型（11 张表 · 14 个索引）

| 表名 | 用途 |
| ---- | ---- |
| `student_roster` | 学院预置学籍名册，学生注册时核验 12 位学号与姓名 |
| `users` | 账号体系（`student` / `teacher` / `admin`），密码以 Werkzeug scrypt 加盐哈希存储 |
| `batches` | 申报批次（起止日期、单项经费上限、启用状态） |
| `projects` | 项目主表（申报内容、预算、状态、申报书与结题报告） |
| `project_members` | 团队成员与组队邀请状态（含负责人与待确认邀请上限 5 人） |
| `reviews` | 导师评审记录（0–100 评分、意见、结论） |
| `progress_logs` | 阶段实施进度日志 |
| `expenses` | 经费支出明细（含凭证说明，写锁内精确到分防并发超支校验） |
| `notifications` | 站内通知（组队邀请、评审/立项结果、改密提醒） |
| `audit_logs` | 项目全周期操作审计轨迹 |
| `system_settings` | 系统配置（AI 三级降级参数、教务人工联系窗口） |

项目状态流转：`draft` → `pending_review` → `pending_approval` / `returned` → `approved` / `rejected` → `final_submitted` → `completed`（支持导师评审前学生无损撤回、终审前原评审导师撤回重评及无经费/无结题前管理员撤回）。
