# Task Manager API

一个面向前端转全栈练习的 FastAPI 项目，包含：

- 用户注册、登录、`JWT` 鉴权
- 任务 `CRUD`
- 任务分页、状态筛选、关键词搜索
- 用户权限隔离：普通用户只能访问自己的任务，管理员可访问全部
- 文件上传、附件列表、下载和删除
- `pytest` 接口测试
- `Docker` / `docker compose` 启动

## 本地启动

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
uvicorn app.main:app --reload
```

启动后访问：

- API: http://127.0.0.1:8000
- Swagger 文档: http://127.0.0.1:8000/docs
- 健康检查: http://127.0.0.1:8000/health

## Docker 启动

```bash
docker compose up --build
```

## 可选管理员

公共注册接口只创建普通用户。需要管理员账号时，在 `.env` 或部署环境里配置：

```bash
FIRST_ADMIN_EMAIL=admin@example.com
FIRST_ADMIN_PASSWORD=strong-password-123
```

应用启动时会自动创建该管理员；如果邮箱已存在，不会重复创建。

## 运行测试

```bash
pytest
```

## 常用接口

注册：

```bash
curl -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@example.com","password":"password123"}'
```

登录：

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=alice@example.com&password=password123"
```

创建任务：

```bash
curl -X POST http://127.0.0.1:8000/tasks \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"title":"Learn FastAPI","description":"Build a real API","priority":2}'
```

搜索任务：

```bash
curl "http://127.0.0.1:8000/tasks?q=fastapi&page=1&size=10" \
  -H "Authorization: Bearer <TOKEN>"
```

上传附件：

```bash
curl -X POST http://127.0.0.1:8000/tasks/1/attachments \
  -H "Authorization: Bearer <TOKEN>" \
  -F "file=@README.md"
```
