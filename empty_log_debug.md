# 空日志文件问题分析

## 🔍 问题现象

文件 `hm1l_engine_20260217_064457.log` 是 0 字节,创建时间是 2026-02-17 14:44

## 🐛 可能的原因

### 原因 1: 日志文件被创建但程序立即崩溃

当 `FileHandler` 创建文件时,文件会被立即创建(0字节),但如果程序在写入任何日志之前就崩溃,文件会保持为空。

**证据**:
- 文件存在但大小为 0
- 文件创建时间是 14:44 (06:44 UTC)

### 原因 2: 日志处理器未正确刷新

Python 的日志系统使用缓冲,如果程序异常退出,缓冲区中的日志可能不会被写入文件。

### 原因 3: 程序在 `_setup_logging` 之后立即退出

可能的退出点:
1. 数据库连接失败
2. 配置验证失败
3. 其他初始化错误

## 🔧 调试建议

### 1. 检查是否有错误输出

运行命令时查看终端输出:
```bash
duo backtest hm1l --start 2025-12-01 --end 2025-12-02 --enable-logs 2>&1 | tee debug.log
```

### 2. 添加立即刷新

修改 `_setup_logging` 方法,添加立即刷新:

```python
def _setup_logging(self, log_dir: str) -> None:
    # ... 现有代码 ...
    
    # 立即写入一条日志并刷新
    logger.info(f"📝 Log file: {self._log_file_path}")
    for handler in logging.getLogger().handlers:
        handler.flush()  # 强制刷新
```

### 3. 添加异常处理

在 `__init__` 方法中添加异常处理:

```python
def __init__(self, config, verbose=True, strategy=None):
    try:
        # ... 现有代码 ...
        
        # Set up logging if log_dir is provided
        if config.log_dir:
            self._setup_logging(config.log_dir)
            logger.info("✅ Logging initialized successfully")
            
    except Exception as e:
        # 确保错误被记录
        if hasattr(self, '_log_file_path'):
            logger.exception(f"❌ Initialization failed: {e}")
        raise
```

### 4. 检查日志级别

确保日志级别设置正确:
```python
# 在 _setup_logging 中
logging.getLogger().setLevel(logging.DEBUG)  # 临时改为 DEBUG
```

## 💡 快速修复

最简单的修复是在 `_setup_logging` 方法末尾添加强制刷新:

```python
def _setup_logging(self, log_dir: str) -> None:
    """Set up file logging for backtest execution."""
    import os
    from datetime import datetime, timezone
    
    os.makedirs(log_dir, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    log_filename = f"hm1l_engine_{timestamp}.log"
    self._log_file_path = os.path.join(log_dir, log_filename)
    
    # Add file handler to root logger
    file_handler = logging.FileHandler(self._log_file_path, encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logging.getLogger().addHandler(file_handler)
    
    logger.info(f"📝 Log file: {self._log_file_path}")
    
    # 🔧 强制刷新,确保日志被写入
    file_handler.flush()
```

这样即使程序立即崩溃,至少第一条日志会被写入文件。
