# 大学生创新创业项目管理系统

> 广州城市理工学院 · 计算机工程学院 · 软件工程实践 第 7 组课程项目

面向高校“大学生创新创业训练计划”的全流程多端线上协作管理系统，覆盖**学生实名注册与立项申报 → 组队邀请 → 指导教师评审 → 学院立项终审 → 过程台账（进度 / 经费防超支）→ 结题验收归档**全链路，内置 **AI 申报体检与政策答疑（Okapi BM25 轻量 RAG 锚定 + 三级降级 + 置信度门控选择性拒答）**、**GCU Aura 广城理紫视觉体系**与**规则感知聚光灯导览引擎**。

全站静态资源 100% 自托管、零外部 CDN 依赖，既支持校园内网独立部署供学生、导师、管理员三端协同，也支持答辩现场本地免外网稳定演示。

---

## 技术栈与学术方法支撑

| 层次   | 选型与方法依据                                                                 |
| ------ | ------------------------------------------------------------------------------ |
| 语言   | Python 3.11                                                                    |
| Web    | Flask（Jinja2 模板 + Session 会话鉴权 + RBAC 角色访问控制）                    |
| 数据   | SQLite 3（`sqlite3` 标准库，11 张表 14 个索引，零外部数据库服务依赖）          |
| 安全   | Werkzeug `generate_password_hash` 加盐哈希 + 角色/数据权限校验 + `DACHUANG_DEMO` 演示开关 |
| 测试   | pytest（21 条自动化验收用例 `TC-01` ~ `TC-21`，独立临时库运行）                |
| AI     | 云端 OpenAI 兼容接口 → 本机/内网 Ollama → 内置 BM25+CharBigram 规则库（三级降级 + 轻量 RAG 锚定 + 置信度门控选择性拒答，仅用 `urllib`/`math` 标准库） |
| 前端   | 静态资源全自托管原生 HTML / CSS / JavaScript + 内联 SVG（零外部 CDN/字体引用，满足 WCAG 2.1 AA 对比度与无障碍标准） |
| 部署   | 支持本地/校园内网直启与 Vercel Serverless（`wsgi.py` + `pyproject.toml`）      |

### 核心方法与权威期刊依据

- **检索增强与防幻觉选择性拒答**：`ai_assistant.py` 采用 Okapi BM25 + 中文字符二元组混合检索（Robertson & Zaragoza, 2009），在**调用大模型之前**先经置信度门控（τ=2.8）拦截知识边界外的无关提问直接转人工（Wen et al., *TACL*, 2025; Huang et al., *ACM TOIS*, 2025）；置信度达标后召回 Top-3 校方政策条款作为事实锚定上下文送入三级引擎（Li et al., *Computers & Education: AI*, 2025; Lee, *Education and Information Technologies*, 2025），并保留 `[NEED_HUMAN]` 协议二次兜底，知识库外冷门政策可通过人工受理反馈持续迭代（完善性维护）。
- **无障碍与可用性闭环治理**：前端依据 WCAG 2.1 AA 与 Nielsen 可用性启发式完成全站对比度提升（`--muted-2` ≥ 4.5:1）、Design Token 统一收敛、语义状态一致配色、字段级错误定位、`inert` 键盘焦点隔离与 ARIA 选项卡键盘导航（Vera-Amaro & Rojano-Cáceres, *Information and Software Technology*, 2025）。
- **RBAC 权限与确定性状态机**：基于三角色访问控制模型（Sandhu et al., *IEEE Computer*, 1996）与确定性有限状态机，结合 `audit_logs` 全程留痕与 `used + remaining == budget_total` 经费不变量校验。

---

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 初始化数据库（建表 + 索引 + 演示数据，可重复执行）
python db.py

# 3. 启动本地服务
python app.py
```

默认访问地址：<http://127.0.0.1:5000>

> 常用环境变量：
> - `DACHUANG_DB_PATH`：自定义 SQLite 数据库路径（默认 `data/dachuang.db`）。
> - `DACHUANG_SECRET_KEY`：生产/多实例部署会话签名密钥（未配置时本地自动使用进程级随机密钥）。
> - `DACHUANG_DEMO`：登录页演示账号一键填入区开关（默认 `1` 便于课程演示，校内正式部署设为 `0` 即可隐藏）。
> - `DACHUANG_DEBUG`：Flask 调试器开关（默认 `0` 关闭）。

### 运行自动化验收测试

```bash
python -m pytest -v tests/test_acceptance.py
```

全部 21 条用例均使用独立的临时 SQLite 数据库与临时上传目录，不会污染 `data/dachuang.db` 与 `uploads/`。

---

## 演示账号

| 用户名     | 密码       | 角色    | 说明                        |
| ---------- | ---------- | ------- | --------------------------- |
| `student1` | `123456`   | student | 学生负责人，学号 202501020001 |
| `student2` | `123456`   | student | 团队成员，学号 202501020002   |
| `teacher1` | `123456`   | teacher | 指导教师                    |
| `admin`    | `admin123` | admin   | 创新创业学院管理员          |

数据库中仅保存密码加盐哈希；登录页在 `DACHUANG_DEMO=1` 时提供演示账号一键填入功能（设 `DACHUANG_DEMO=0` 即隐藏）。

> 以上均为**课程演示账号**，默认监听 `127.0.0.1:5000`。正式校园内网或公网部署前请先修改全部账号密码、设置 `DACHUANG_DEMO=0` 与 `DACHUANG_SECRET_KEY`，并补充 CSRF 防护与登录限流。

---

## 目录结构

```text
dachuang_system/
├── app.py                  # 应用工厂：蓝图装配、全局上下文（含 DACHUANG_DEMO 与批次上下文）、工作台与错误页
├── auth.py                 # 认证与权限：登录/注册（名册核验）/改密（字段级错误定位）/用户搜索与批量重置/名册导入
├── projects.py             # 项目域：批次管理、立项申报、列表排序与分页、详情、组队邀请、撤回、通知中心
├── workflow.py             # 流程域：导师评审、学院终审、进度经费、结题验收、五阶段管道数据看板与 CSV
├── ai_assistant.py         # AI 域：Okapi BM25 轻量 RAG 检索、三级降级调用器、申报体检、选择性拒答转人工
├── db.py                   # 数据层：连接、11 张表、14 个索引、演示种子数据
├── wsgi.py                 # WSGI / Vercel Serverless 部署入口
├── pyproject.toml          # 项目元数据与 Vercel entrypoint 配置
├── requirements.txt        # 依赖清单
├── README.md               # 项目说明文档
├── static/
│   ├── css/style.css       # GCU Aura 全自托管样式（Design Token 统一收敛、WCAG AA 对比度、管道看板与响应式）
│   ├── js/guide.js         # 业务规则感知聚光灯导览引擎（inert 防穿透、指标舱避让、单击跳过）
│   ├── img/gcu_logo.png    # 广州城市理工学院校徽资源
│   └── templates/          # 标准申报书 .docx 模板（zipfile 手写 OOXML 生成）
├── templates/              # Jinja2 页面模板（base / login / dashboard / projects / workflow / ai / admin）
├── tests/
│   └── test_acceptance.py  # 21 条自动化验收测试套件（TC-01 ~ TC-21）
├── data/                   # SQLite 数据库目录（.db 不入库）
└── uploads/                # 立项申报书与结题报告上传目录（不入库）
```

---

## 数据模型（11 张表 · 14 个索引）

| 表名              | 用途                                               |
| ----------------- | -------------------------------------------------- |
| `student_roster`  | 学院预置学籍名册，学生注册时核验 12 位学号与姓名   |
| `users`           | 账号体系（`student` / `teacher` / `admin`）        |
| `batches`         | 申报批次（起止日期、单项经费上限、启用状态）       |
| `projects`        | 项目主表（申报内容、预算、状态、申报书与结题报告） |
| `project_members` | 团队成员与组队邀请状态（含负责人上限 5 人）        |
| `reviews`         | 导师评审记录（0–100 评分、意见、结论）             |
| `progress_logs`   | 阶段实施进度日志                                   |
| `expenses`        | 经费支出明细（含凭证说明，精确到分防超支校验）     |
| `notifications`   | 站内通知（组队邀请、评审/立项结果、改密提醒）      |
| `audit_logs`      | 项目全周期操作审计轨迹                             |
| `system_settings` | 系统配置（AI 三级降级参数、教务人工联系窗口）      |

项目状态流转：`draft` → `pending_review` → `pending_approval` / `returned` → `approved` / `rejected` → `final_submitted` → `completed`（支持导师评审前学生无损撤回、终审前导师撤回重评及管理员撤回）。

---

## 分阶段完成情况

- **第 1 步（数据层与骨架）**：SQLite 11 表 14 索引、外键约束、演示种子数据与环境变量路径覆盖。
- **第 2 步（认证与权限）**：`@login_required` / `@role_required`、12 位学号名册实名核验注册、强制改密、管理员用户搜索与批量重置密码（常驻结果提示）、CSV（UTF-8/GBK）批量导入名册。
- **第 3 步（申报与组队）**：批次管理、`zipfile` 手写 OOXML `.docx` 模板下载、草稿/提交双通道、项目列表多维排序与分页、附件白名单（≤10MB）、五步流程条与站内学号组队邀请。
- **第 4 步（AI 赋能与权威方法落地）**：Okapi BM25 + 字符二元组混合检索 + 轻量 RAG 上下文锚定 + 云端/Ollama/规则库三级降级、`think` 标签剥离、6 维 0–100 分申报体检仪表盘、4 类政策答疑（支持 `AbortController` 中止生成与清空确认）及置信度门控选择性拒答转人工。
- **第 5 步（流程与看板）**：导师评审、学院立项终审、经费防超支台账、结题归档只读锁定、数据看板（数据截至时间、全校经费执行总进度条与距超支余量、五阶段横向管道轨道、内联 SVG 类别柱状图与 14 列 UTF-8 BOM CSV 导出）及三端无损撤回流程。
- **第 6 步（GCU Aura 视觉、可用性与无障碍治理及全量验收）**：
  - 全站静态资源 100% 自托管零外部 CDN 依赖，CSS 色值 100% 收敛至 `:root` Design Token，`--muted-2` 提深至 `#687082`（WCAG 2.1 AA ≥4.5:1），状态语义配色跨列表/看板严格一致；核心表单支持字段级错误定位与自动聚焦。
  - **业务规则感知聚光灯导览**：自动识别全站 12 页 × 3 角色并注入实时批次截止日与预算余量提示，支持 `inert` 键盘防穿透、指标舱碰撞避让与单击直出跳过。
  - 21 条自动化验收测试（`TC-01` ~ `TC-21`）全部通过，兼容本地/校园内网直启与 Vercel Serverless 部署。
