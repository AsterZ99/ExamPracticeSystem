# DEVELOPMENT.md  
开发文档 – 局域网考试练习系统

---

## 1. 项目概述
- **系统类型**：局域网网页考试练习平台  
- **前端技术栈**：Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus  
- **包管理**：前端使用 `pnpm`  
- **后端技术栈**：Python FastAPI + Pydantic + PostgreSQL  
- **数据库**：PostgreSQL，支持多用户并发读写  
- **部署方式**：
  - 前端静态文件部署至 Nginx 或 FastAPI 静态目录
  - 后端 API 服务部署在局域网服务器
  - 局域网用户通过浏览器访问前端页面

---

## 2. 项目目录结构

```
/project-root
│
├── backend/        # FastAPI 后端
│   ├── app/
│   │   ├── main.py    # FastAPI 启动入口
│   │   ├── api/       # API 路由
│   │   ├── models.py  # 数据库模型（SQLAlchemy / Pydantic）
│   │   ├── services/  # 核心业务逻辑
│   │   ├── agent/     # AI Agent 功能（错题本、排行榜）
│   │   └── utils/     # 工具类（加密、校验等）
│   └── requirements.txt  # Python 依赖
│
├── frontend/       # Vue 前端
│   ├── src/
│   │   ├── components/ # UI 组件
│   │   ├── pages/      # 页面组件
│   │   ├── router/     # Vue Router 配置
│   │   ├── store/      # Pinia 状态管理
│   │   └── services/   # HTTP 请求服务 (http.ts)
│   └── package.json
│
├── docs/
│   ├── requirements/   # 需求文档
│   └── DEVELOPMENT.md
│
└── scripts/            # 部署脚本、初始化脚本
```


---

## 3. 数据库设计

### 3.1 users
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 用户唯一ID |
| username | varchar | 用户名 |
| password_hash | varchar | 密码哈希 |
| create_time | timestamp | 注册时间 |
| role | enum | 普通用户 / 管理员 |

### 3.2 questions
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 题目ID |
| type | enum | 单选/多选/判断/填空/简答 |
| content | text | 题干 |
| options | json | 可选项（针对选择题） |
| answer | text/json | 正确答案 |
| score | int | 分值 |
| tags | text[] | 标签/知识点 |
| difficulty | int | 难度等级 |

### 3.3 exams
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 组卷ID |
| name | varchar | 组卷名称 |
| question_ids | int[] | 题目ID列表 |
| create_time | timestamp | 创建时间 |

### 3.4 attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 尝试记录ID |
| user_id | int | 用户ID |
| exam_id | int | 组卷ID |
| answers | json | 用户答案 |
| score | int | 得分 |
| timestamp | timestamp | 提交时间 |

### 3.5 wrongs
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 错题记录ID |
| user_id | int | 用户ID |
| question_id | int | 题目ID |
| last_attempt | timestamp | 最近一次练习时间 |
| wrong_count | int | 错误次数 |

---

## 4. 后端 API 设计（FastAPI）

### 4.1 用户管理
- **POST /users/register** – 用户注册
- **POST /users/login** – 用户登录
- **GET /users/{id}** – 获取用户信息
- **GET /users/{id}/dashboard** – 获取个人看板数据

### 4.2 题库管理
- **POST /questions/import** – 导入题库（CSV/Excel）
- **GET /questions** – 查询题目（可筛选题型/标签/难度）
- **GET /questions/{id}** – 获取单题信息
- **PUT /questions/{id}** – 编辑题目
- **DELETE /questions/{id}** – 删除题目

### 4.3 组卷与练习
- **POST /exams** – 创建组卷
- **GET /exams/{id}** – 获取组卷信息
- **POST /exams/{id}/submit** – 提交答案
- **GET /exams/{id}/results** – 获取成绩

### 4.4 错题本
- **GET /users/{id}/wrongs** – 获取错题
- **POST /users/{id}/wrongs/retry** – 再练习
- **DELETE /users/{id}/wrongs/{question_id}** – 删除错题

### 4.5 排行榜
- **GET /pk/rankings** – 全局排行榜
- **GET /exams/{id}/rankings** – 获取指定组卷排行榜

---

## 5. 前端架构说明
- **UI 组件库**：Element Plus
- **页面**：
  - 登录/注册
  - 题库管理（管理员）
  - 练习页面（顺序/乱序、题型选择）
  - 个人看板页面（统计图、错题本）
  - 排行榜页面（组卷排名、全局排名）
- **状态管理**：
  - Pinia 管理用户信息、练习进度、排行榜数据
- **服务封装**：
  - `frontend/src/services/http.ts`：统一管理 API 调用、错误处理、请求拦截

---

## 6. 部署方案
- **前端**：
  - 打包为静态文件 → Nginx 或 FastAPI 静态目录
  - 浏览器访问局域网 IP + 端口
- **后端**：
  - FastAPI + Uvicorn/Gunicorn
  - API 服务绑定局域网 IP
- **数据库**：
  - PostgreSQL 单机部署
  - 支持并发读写，局域网内访问
- **多用户场景**：
  - 前端请求通过 HTTP 调用后端 API
  - 后端保证事务一致性，错题本、练习提交、排行榜更新正确

---

## 7. 验收与测试说明
- 用户登录/注册功能通过表单验证及后端认证测试
- 题库导入成功，题型、分值、标签解析正确
- 练习提交计算成绩、更新错题本准确
- 排行榜在用户提交组卷后正确更新排名
- 前端页面显示正确，无卡顿
- API 响应时间 < 500ms，支持几十人同时使用

---

## 8. 开发约束
- 前端组件按模块拆分，禁止超大文件
- 后端 API 遵循 REST 风格
- 异常处理需清晰可追踪
- 所有代码需可复现、可测试、可交接

---