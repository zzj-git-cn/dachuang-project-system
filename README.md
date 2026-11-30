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
├── app.py                  # Flask 应用入口（第 2 步实现）
├── db.py                   # 数据层：连接、建表、索引、种子数据
├── requirements.txt        # 依赖清单
├── README.md               # 项目说明
├── data/                   # SQLite 数据库文件目录（.db 不入库）
├── uploads/                # 立项书、结题报告等上传文件目录（不入库）
└── tests/                  # pytest 测试用例（后续步骤补充）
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

## 后续计划

1. **第 2 步**：`app.py` 基础框架、登录鉴权、角色路由
2. **第 3 步**：学生端申报与管理端评审流程
3. **第 4 步**：进度 / 经费 / 通知与审计
4. **第 5 步**：AI 辅助功能与 pytest 覆盖