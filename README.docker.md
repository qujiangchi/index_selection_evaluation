# Index Selection Evaluation - Docker Usage

本指南介绍如何使用Docker和Docker Compose运行Index Selection Evaluation项目。

## 前提条件

- Docker 20.10+ 
- Docker Compose 1.29+

## 快速开始

### 1. 构建和启动服务

在项目根目录下执行以下命令：

```bash
docker-compose up -d
```

该命令会：
- 构建应用镜像
- 启动PostgreSQL数据库服务（包含HypoPG扩展）
- 运行应用服务

### 2. 查看应用日志

```bash
docker-compose logs -f app
```

### 3. 进入应用容器

```bash
docker-compose exec app bash
```

进入容器后，您可以：

- 运行测试：
  ```bash
  python3 -m unittest discover tests
  ```

- 运行特定配置的索引选择评估：
  ```bash
  python3 -m selection example_configs/config.json
  ```

- 运行自定义配置：
  ```bash
  python3 -m selection custom_configs/your_config.json
  ```

### 4. 停止服务

```bash
docker-compose down
```

### 5. 清理所有资源（包括数据卷）

```bash
docker-compose down -v
```

## 配置说明

### Dockerfile

- 使用Python 3.10-slim作为基础镜像
- 安装必要的系统依赖（gcc, libpq-dev, git等）
- 复制项目文件并安装Python依赖
- 设置工作目录和环境变量

### docker-compose.yml

包含两个服务：

1. **postgres**：PostgreSQL 15数据库服务
   - 自动构建和安装HypoPG扩展
   - 配置健康检查
   - 持久化数据存储

2. **app**：应用服务
   - 依赖于PostgreSQL服务
   - 挂载项目目录，方便开发和调试
   - 自动运行测试和示例配置

## 自定义配置

### 修改数据库密码

编辑`docker-compose.yml`文件，修改以下环境变量：

```yaml
environment:
  - POSTGRES_PASSWORD=your_new_password
```

### 修改PostgreSQL版本

编辑`docker-compose.yml`文件，修改PostgreSQL镜像版本：

```yaml
image: postgres:14  # 或其他版本
```

### 添加自定义配置文件

将自定义配置文件放在`custom_configs/`目录下，然后在容器中运行：

```bash
python3 -m selection custom_configs/your_config.json
```

## 性能优化建议

1. **增加内存限制**：如果运行大规模基准测试，可以在`docker-compose.yml`中为服务添加内存限制：
   ```yaml
   deploy:
     resources:
       limits:
         memory: 8G
   ```

2. **使用本地卷**：对于大规模数据，可以将数据目录挂载到本地SSD，以获得更好的性能。

3. **调整PostgreSQL配置**：根据需要调整PostgreSQL的配置参数，如`shared_buffers`、`work_mem`等。

## 常见问题

### 1. 数据库连接失败

- 确保PostgreSQL服务已正常启动
- 检查环境变量中的数据库连接字符串是否正确
- 查看数据库日志：`docker-compose logs postgres`

### 2. HypoPG扩展安装失败

- 确保hypopg目录存在且包含正确的源码
- 查看数据库日志，检查编译错误

### 3. 测试失败

- 确保数据库服务已完全启动
- 检查测试配置是否正确
- 查看测试日志，定位具体错误

## 开发模式

在开发过程中，您可以修改代码后重新启动应用服务，而无需重新构建镜像：

```bash
docker-compose restart app
```

或者使用以下命令在前台运行服务，以便实时查看日志：

```bash
docker-compose up app
```

## 持续集成

您可以将Docker Compose集成到CI/CD流程中，例如：

```bash
# 构建镜像
docker-compose build

# 运行测试
docker-compose run app python3 -m unittest discover tests

# 运行基准测试
docker-compose run app python3 -m selection example_configs/config.json
```

## 许可证

与项目相同，本Docker配置文件遵循MIT许可证。
