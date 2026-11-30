# 大学生创新创业项目管理系统

> 软件基础实践 · 第 7 组课程项目

面向高校"大学生创新创业训练计划"的全流程管理系统，覆盖**学生申报 → 指导教师评审 → 学院立项 → 过程记录（进度 / 经费）→ 结题验收**的主链路，并为管理员提供批次、账号与系统配置管理能力。

## 技术栈

| 层次    | 选型                                        |
| ------- | ------------------------------------------- |
| 语言    | Python 3.11                                 |
| Web     | Flask（Jinja2 模板 + Session 会话鉴权）      |
| 数据    | SQLite 3（`sqlite3` 标准库，无需额外服务）   |
| 密码    | Werkzeug `generate_password_hash` 加盐哈希   |
| 测试    | pytest                                      |
| AI      | 云端 OpenAI 兼容接口 → 本地 Ollama → 内置规则库（三级降级，仅 `urllib`） |
| 前端    | 原生 HTML / CSS / JavaScript（Bootstrap 5 风格） |

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 初始化数据库（建表 + 索引 + 演示数据，可重复执行）
python db.py

# 3. 启动服务
python app.py
```

默认访问地址 <http://127.0.0.1:5000>。

> 数据库默认落在 `data/dachuang.db`。如需指定其他位置，设置环境变量 `DACHUANG_DB_PATH` 即可，例如：
>
> ```bash
> set DACHUANG_DB_PATH=D:\tmp\test.db    # Windows
> export DACHUANG_DB_PATH=/tmp/test.db   # Linux / macOS
> ```

## 演示账号

| 用户名     | 密码       | 角色    | 说明                     |
| ---------- | ---------- | ------- | ------------------------ |
| `student1` | `123456`   | student | 学生，学号 202501020001 |
| `student2` | `123456`   | student | 学生，学号 202501020002 |
| `teacher1` | `123456`   | teacher | 指导教师                 |
| `admin`    | `admin123` | admin   | 创新创业学院管理员       |

数据库中只保存密码哈希，种子数据由 `werkzeug.security.generate_password_hash` 生成。

## 目录结构

```text
dachuang_system/
├── app.py                  # 应用工厂：蓝图装配、上下文注入、首页、错误页
├── auth.py                 # 认证与权限：登录 / 注册 / 改密 / 用户与名册管理
├── projects.py             # 项目域：批次、申报、详情、组队邀请、通知中心
├── workflow.py             # 流程域：评审、立项、进度经费、结题验收、数据看板
├── ai_assistant.py         # AI 域：三级降级调用器、申报预审、政策答疑、配置页
├── db.py                   # 数据层：连接、建表、索引、种子数据
├── requirements.txt        # 依赖清单
├── README.md               # 项目说明
├── static/css/style.css    # 全站样式（纯离线，不引用任何 CDN）
├── templates/              # Jinja2 模板：base / login / projects/ / admin/ / ai/ / workflow/
├── static/templates/       # 申报书 .docx 模板（zipfile 手写 OOXML 生成）
├── data/                   # SQLite 数据库文件目录（.db 不入库）
├── uploads/                # 立项书、结题报告等上传文件目录（不入库）
└── tests/                  # pytest 测试用例（第 6 步统一补充）
```

## 数据模型（11 张表）

| 表名              | 用途                                         |
| ----------------- | -------------------------------------------- |
| `student_roster`  | 学院预置学籍名册，注册时校验学号真实性       |
| `users`           | 账号体系（student / teacher / admin 三种角色） |
| `batches`         | 申报批次（起止时间、经费上限、是否开放）     |
| `projects`        | 项目主表（申报内容、预算、状态、附件、结题报告） |
| `project_members` | 项目成员与邀请状态                           |
| `reviews`         | 教师评审记录（评分、意见、结论）             |
| `progress_logs`   | 项目进度日志（分阶段记录）                   |
| `expenses`        | 经费支出明细（含票据说明）                   |
| `notifications`   | 站内通知（已读 / 未读）                      |
| `audit_logs`      | 项目操作审计轨迹                             |
| `system_settings` | 系统配置（AI 接口、人工联系方式等）          |

项目状态流转：`draft` → `pending_review` → `approved` / `rejected` → `in_progress` → `completed`。

## 第 1 步完成内容

- [x] 依赖安装（Flask、pytest）
- [x] 项目骨架与 Git 仓库初始化
- [x] `.gitignore` / `requirements.txt` / `README.md`
- [x] `db.py`：路径解析、外键约束、`sqlite3.Row`、11 张表、14 个索引
- [x] 演示种子数据：10 条学籍、4 个账号、1 个批次、2 个示例项目
- [x] `python db.py` 自检通过，首次提交入库

## 第 2 步完成内容

- [x] `auth.py`：`@login_required` / `@role_required(*roles)` 装饰器（HTML 跳转、API 返回 401/403）
- [x] 登录 / 退出 / 修改密码，登录态写入 session（含 `must_change_password`）
- [x] 学生注册：12 位学号正则 + 名册姓名逐字核验 + 学号/用户名唯一性 + 学院自动带出
- [x] 管理员用户管理：账号列表、重置密码（学号后 6 位）、站内通知、强制改密标记
- [x] 管理员名册管理：手动新增 / 更新，CSV 批量导入（UTF-8 / UTF-8-SIG / GBK）
- [x] 离线 UI：高校蓝配色顶栏、角色徽章、未读通知角标、强制改密提示条、一键填充演示账号
- [x] 403 / 404 / 413 错误页；43 项 `test_client` 验收用例全部通过

## 第 3 步完成内容

- [x] `projects.py`：批次管理、项目申报、详情、组队邀请、通知中心
- [x] 标准申报书 `.docx` 模板（`zipfile` 手写 OOXML，含基本信息表/立项依据/研究内容/进度安排/经费预算）
- [x] 管理员批次管理：新建批次、启用 / 停用、项目数统计
- [x] 学生申报：草稿与提交评审双通道、附件 UUID 落盘（.pdf/.docx/.png/.jpg，≤10MB）、金额与简介长度校验
- [x] 项目列表筛选（状态 / 类型 / 关键词）与详情页 5 步横向进度条、操作时间线
- [x] 站内组队：12 位学号邀请、5 人上限、通知中心同意 / 拒绝、反馈通知
- [x] 65 项 `test_client` 用例全部通过（含 4 类非法输入与越权访问）

## 第 4 步完成内容

- [x] `ai_assistant.py`：三级优雅降级（云端 API → 本地 Ollama → 内置规则库），仅用标准库 `urllib.request`
- [x] 推理模型 `think` 标签自动剥离；任一级失败都不返回 500，降级时给出明确说明
- [x] AI 申报体检：内置规则确定性打分（0–100，6 项红黄绿），申报页右侧可视化仪表盘
- [x] 政策答疑：4 分类、≥19 条 FAQ、关键词 + 二元字符重合度检索、置信度阈值
- [x] 防胡说转人工：显式意图、`[NEED_HUMAN]` 标记、低置信度三路兜底，附人工联系方式卡片
- [x] 管理员配置页：三级模式切换、DeepSeek / 百炼预设、密钥留空保持不变、联系方式实时同步
- [x] 57 项 `test_client` 用例全部通过（含双不可达降级与 403 / 401 校验）

## 第 5 步完成内容

- [x] `workflow.py`：导师评审 → 管理员立项 → 中期执行 → 结题验收完整状态机
- [x] 评审：0–100 整数评分、非空意见、推荐立项 / 退回修改，写入评审记录、审计与站内通知
- [x] 立项终审：仅对 `pending_approval` 生效，批准 / 不予立项 + 审批备注
- [x] 中期：进度日志与经费登记，实时 `SUM(amount)` 防超支，超额精确到分拦截且不入库
- [x] 结题：报告上传（UUID 落盘、格式与大小白名单）、管理员验收通过 → `completed` 只读锁定
- [x] 数据看板：6 张 KPI、内联 SVG 柱状图 / 条形图、学院汇总，零外部依赖
- [x] CSV 导出：`text/csv; charset=utf-8-sig` + BOM，14 列字段与页面口径一致
- [x] 66 项 `test_client` 全生命周期用例全部通过

## 后续计划

1. **第 6 步**：pytest 用例统一沉淀到 `tests/` 并接入回归，收尾清理