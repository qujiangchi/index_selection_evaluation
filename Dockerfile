FROM python:3.10-slim

# 设置工作目录
WORKDIR /app

# 安装系统依赖（优化版本：使用--no-install-recommends减少安装包，使用--yes自动确认）
RUN apt-get update --yes && apt-get install --yes --no-install-recommends \
    gcc \
    libpq-dev \
    git \
    curl \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# 先复制requirements.txt，利用Docker层缓存
COPY requirements.txt /app/

# 安装Python依赖
RUN pip install --no-cache-dir -r requirements.txt

# 复制项目文件
COPY . /app

# 设置环境变量
ENV PYTHONPATH=/app

# 运行命令
CMD ["python3", "-m", "selection", "example_configs/config.json"]