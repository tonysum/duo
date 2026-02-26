---
description: 将使用Sqlite连接数据库的方式，改为Postgresql
---

# 这是书库去迁移的指导

## 连接数据
from backend.data.postgres import get_postgres_db

## 注意改变查询语句适合postgresql