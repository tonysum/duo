---
description: 部署 duo-live 到云服务器
---

# 部署 duo-live

## 前置条件

- 云服务器 SSH 可访问
- 服务器已安装 Python 3.11+、Node.js 18+
- 用户提供服务器 IP 和部署路径

## 后端部署

1. 确认 duo-live 后端代码位置（通常在 `~/duo-live/` 或用户指定路径）

2. 将代码同步到服务器：
```bash
rsync -avz --exclude '.venv' --exclude '__pycache__' --exclude 'node_modules' \
  /path/to/duo-live/ user@server:/path/to/duo-live/
```

3. 在服务器上安装依赖：
```bash
ssh user@server "cd /path/to/duo-live && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
```

4. 配置环境变量（`.env` 文件）：
   - `BINANCE_API_KEY`
   - `BINANCE_API_SECRET`
   - `DATABASE_URL`（如需要）

5. 启动后端服务：
```bash
ssh user@server "cd /path/to/duo-live && nohup .venv/bin/python main.py > logs/app.log 2>&1 &"
```

## 前端部署

6. 本地构建前端：
```bash
cd /path/to/duo-live/frontend && npm run build
```

7. 将构建产物同步到服务器：
```bash
rsync -avz /path/to/duo-live/frontend/out/ user@server:/path/to/duo-live/frontend/out/
```

8. 在服务器上启动前端（或配置 Nginx 指向 out/ 目录）

## 验证

9. 检查后端 API 是否正常响应：
```bash
curl http://server-ip:port/api/health
```

10. 在浏览器中访问前端页面确认功能正常

## 注意事项

- 部署前确认所有 API Key 和敏感信息不在代码仓库中
- 如果有正在运行的实盘交易，部署前先暂停信号监听
- 保留旧版本备份以便回滚
