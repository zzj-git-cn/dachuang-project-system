# 大学生创新创业项目管理系统

> 广州城市理工学院 · 计算机工程学院 · 软件工程实践 第 7 组课程项目

面向高校“大学生创新创业训练计划”的全流程协作管理系统，覆盖**学生实名注册与立项申报 → 组队邀请 → 指导教师评审 → 学院立项终审 → 过程台账（进度 / 经费防超支）→ 结题验收归档**全链路，内置 **AI 申报体检与政策答疑（三级降级）**、**GCU Aura 离线视觉体系**与**智能页面识别聚光灯导览系统**。

---

## 技术栈

| 层次   | 选型                                                                 |
| ------ | -------------------------------------------------------------------- |
| 语言   | Python 3.11                                                          |
| Web    | Flask（Jinja2 模板 + Session 会话鉴权）                              |
| 数据   | SQLite 3（`sqlite3` 标准库，11 张表 14 个索引，无需额外数据库服务）  |
| 安全   | Werkzeug `generate_password_hash` 加盐哈希 + 角色/数据权限校验       |
| 测试   | pytest（21 条自动化验收用例 `TC-01` ~ `TC-21`）                      |
| AI     | 云端 OpenAI 兼容接口 → 本机 Ollama → 内置规则库（三级降级，仅 `urllib`） |
| 前端   | 100% 离线原生 HTML / CSS / JavaScript + 内联 SVG（零外部 CDN/字体引用） |
| 部署   | 支持本地直启与 Vercel Serverless（`wsgi.py` + `pyproject.toml`）     |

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

> 数据库默认保存在 `data/dachuang.db`。如需指定其他路径，可设置环境变量 `DACHUANG_DB_PATH`：
>
> ```bash
> set DACHUANG_DB_PATH=D:\tmp\test.db    # Windows
> export DACHUANG_DB_PATH=/tmp/test.db   # Linux / macOS
> ```

### 运行自动化验收测试

```bash
python -m pytest -v tests/test_acceptance.py
```

全部 21 条用例均使用独立的临时 SQLite 数据库与临时上传目录，不会污染 `data/dachuang.db` 与 `uploads/`。

---

## 演示账号

| 用户名     | 密码       | 角色    | 说明                      |
| ---------- | ---------- | ------- | ------------------------- |
| `student1` | `123456`   | student | 学生负责人，学号 202501020001 |
| `student2` | `123456`   | student | 团队成员，学号 202501020002   |
| `teacher1` | `123456`   | teacher | 指导教师                  |
| `admin`    | `admin123` | admin   | 创新创业学院管理员        |

数据库中仅保存密码加盐哈希，登录页底部提供演示账号一键填入功能。

> 以上均为**课程演示账号**，密码固定且公开。系统默认只监听 `127.0.0.1:5000`，仅供本机演示与评审使用；如需部署到公网，请先修改全部账号密码、配置 `DACHUANG_SECRET_KEY` 环境变量并补充 CSRF 防护与登录限流。

---

## 目录结构

```text
dachuang_system/
├── app.py                  # 应用工厂：蓝图装配、全局上下文、工作台与错误页
├── auth.py                 # 认证与权限：登录 / 注册（名册核验）/ 改密 / 用户与名册管理
├── projects.py             # 项目域：批次管理、立项申报、详情、组队邀请、撤回、通知中心
├── workflow.py             # 流程域：导师评审、学院终审、进度经费、结题验收、数据看板与 CSV
├── ai_assistant.py         # AI 域：三级降级调用器、申报体检、4 类政策答疑、系统配置
├── db.py                   # 数据层：连接、11 张表、14 个索引、演示种子数据
├── wsgi.py                 # WSGI / Vercel Serverless 部署入口
├── pyproject.toml          # 项目元数据与 Vercel entrypoint 配置
├── requirements.txt        # 依赖清单
├── README.md               # 项目说明文档
├── static/
│   ├── css/style.css       # GCU Aura 全站离线样式（紫晶悬浮胶囊顶栏、聚光灯导览等）
│   ├── js/guide.js         # 智能页面识别 + 聚光灯分步导览引擎（覆盖 12 页 × 3 角色）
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
- **第 2 步（认证与权限）**：`@login_required` / `@role_required`、12 位学号名册实名核验注册、强制改密、管理员用户重置与 CSV（UTF-8/GBK）批量导入名册。
- **第 3 步（申报与组队）**：批次管理、`zipfile` 手写 OOXML `.docx` 模板下载、草稿/提交双通道、附件白名单（≤10MB）、五步流程条与站内学号组队邀请。
- **第 4 步（AI 赋能）**：云端 API → 本机 Ollama → 内置规则库三级降级、`think` 标签剥离、6 维 0–100 分申报体检仪表盘、4 类政策 FAQ 与三路防胡说转人工。
- **第 5 步（流程与看板）**：导师评审、学院立项终审、经费防超支台账、结题归档只读锁定、内联 SVG 数据看板、带 BOM 的 14 列 CSV 导出及三端无损撤回流程。
- **第 6 步（UI 升级、交互导览与全量验收）**：
  - 原创 **GCU Aura** 全站视觉系统（悬浮毛玻璃胶囊顶栏、深紫星芒主视觉舱、圆润指标舱与跨页渐进动效），100% 离线零外链。
  - **智能页面识别 + 聚光灯交互导览**：自动识别全站 12 个页面与 3 种角色，支持新登录自动引导、跳过双选项、内嵌「填入示例并体检」互动试玩与防背景点击穿透。
  - 21 条自动化验收测试（`TC-01` ~ `TC-21`）全部通过，并完成 Vercel Serverless 部署适配。
