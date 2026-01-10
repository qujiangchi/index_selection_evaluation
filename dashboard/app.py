import os
import glob
import json
import logging
import asyncio
import uuid
import datetime
import pandas as pd
import numpy as np
from scipy import stats
from typing import List, Dict, Any, Optional
from collections import deque
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Index Selection Evaluation Dashboard",
    description="A professional dashboard for evaluating and comparing index selection algorithms.",
    version="1.0.0"
)

# 挂载静态文件目录
# Mount static files directory for serving frontend assets
app.mount("/static", StaticFiles(directory="dashboard/static"), name="static")

# 常量定义
RESULTS_DIR = "benchmark_results"
CONFIGS_DIR = "example_configs"
TEMP_CONFIG_DIR = "dashboard/temp_configs"

# 确保目录存在
os.makedirs(TEMP_CONFIG_DIR, exist_ok=True)
os.makedirs(RESULTS_DIR, exist_ok=True)

# 全局状态，用于存储正在运行的任务日志
# Global state to store logs of running tasks
class TaskManager:
    def __init__(self):
        self.active_tasks: Dict[str, Any] = {}
        self.logs: Dict[str, deque] = {}  # task_id -> deque of log lines
        self.websockets: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.websockets.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.websockets:
            self.websockets.remove(websocket)

    async def broadcast_log(self, message: str):
        """推送日志给所有连接的客户端"""
        for connection in self.websockets:
            try:
                await connection.send_text(message)
            except Exception:
                pass

    def add_log(self, message: str):
        """添加日志到内存并广播"""
        # 保留最近 1000 行
        # Keep last 1000 lines
        # self.logs.append(message) 
        # For simplicity, we just broadcast now. 
        # In a real system, we might want per-task logs.
        asyncio.create_task(self.broadcast_log(message))

task_manager = TaskManager()

# 数据模型定义
class AlgorithmConfig(BaseModel):
    name: str
    parameters: Dict[str, Any]

class ExperimentConfig(BaseModel):
    benchmark_name: str
    scale_factor: float
    database_system: str = "postgres"
    algorithms: List[AlgorithmConfig]

# --- API Endpoints ---

@app.get("/")
async def read_index():
    """返回主页"""
    return FileResponse("dashboard/static/index.html")

@app.get("/api/options")
async def get_options():
    """
    获取实验配置选项，包括支持的算法、参数和基准测试。
    Returns available options for configuring an experiment.
    """
    return {
        "benchmarks": ["tpch", "tpcds", "tpchsmall", "tpcdssmall"],
        "database_systems": ["postgres"],
        "algorithms": [
            {
                "name": "extend",
                "label": "Extend (Recursive)",
                "description": "A recursive algorithm that extends the best index configuration.",
                "parameters": [
                    {"name": "budget_MB", "type": "number", "default": 500, "label": "Budget (MB)"},
                    {"name": "max_index_width", "type": "number", "default": 2, "label": "Max Index Width"}
                ]
            },
            {
                "name": "relaxation",
                "label": "Relaxation",
                "description": "Starts with all possible indexes and relaxes (removes) them.",
                "parameters": [
                    {"name": "budget_MB", "type": "number", "default": 500, "label": "Budget (MB)"},
                    {"name": "max_index_width", "type": "number", "default": 2, "label": "Max Index Width"}
                ]
            },
            {
                "name": "db2advis",
                "label": "DB2 Advisor",
                "description": "Simulation of the DB2 Design Advisor algorithm.",
                "parameters": [
                    {"name": "budget_MB", "type": "number", "default": 500, "label": "Budget (MB)"},
                    {"name": "max_index_width", "type": "number", "default": 2, "label": "Max Index Width"},
                    {"name": "try_variations_seconds", "type": "number", "default": 0, "label": "Try Variations (sec)"}
                ]
            },
            {
                "name": "drop",
                "label": "Drop Heuristic",
                "description": "Heuristic approach that drops indexes.",
                "parameters": [
                    {"name": "max_indexes", "type": "number", "default": 5, "label": "Max Indexes"}
                ]
            },
            {
                "name": "auto_admin",
                "label": "AutoAdmin",
                "description": "Microsoft AutoAdmin algorithm.",
                "parameters": [
                    {"name": "max_indexes", "type": "number", "default": 5, "label": "Max Indexes"},
                    {"name": "max_index_width", "type": "number", "default": 2, "label": "Max Index Width"}
                ]
            },
             {
                "name": "dexter",
                "label": "Dexter",
                "description": "Dexter algorithm based on hypothetic indexes.",
                "parameters": [
                    {"name": "min_saving_percentage", "type": "number", "default": 50, "label": "Min Saving %"}
                ]
            },
            {
                "name": "anytime",
                "label": "Anytime",
                "description": "An anytime algorithm that can be stopped at any point.",
                "parameters": [
                    {"name": "budget_MB", "type": "number", "default": 500, "label": "Budget (MB)"},
                    {"name": "max_runtime_minutes", "type": "number", "default": 10, "label": "Max Runtime (min)"}
                ]
            },
            {
                "name": "reinforcement_learning",
                "label": "Reinforcement Learning (DQN)",
                "description": "Deep Q-Network algorithm that learns optimal index configurations through training.",
                "parameters": [
                    {"name": "budget_MB", "type": "number", "default": 500, "label": "Budget (MB)"},
                    {"name": "max_indexes", "type": "number", "default": 15, "label": "Max Indexes"},
                    {"name": "max_index_width", "type": "number", "default": 2, "label": "Max Index Width"},
                    {"name": "dqn_learning_rate", "type": "number", "default": 0.001, "label": "DQN Learning Rate"},
                    {"name": "dqn_gamma", "type": "number", "default": 0.99, "label": "DQN Gamma"},
                    {"name": "dqn_epsilon", "type": "number", "default": 1.0, "label": "DQN Epsilon"},
                    {"name": "dqn_episodes", "type": "number", "default": 100, "label": "DQN Episodes"}
                ]
            }
        ]
    }

@app.post("/api/run")
async def run_experiment(config: ExperimentConfig):
    """
    提交并运行一个新的实验任务。
    Submits and runs a new experiment task.
    """
    task_id = str(uuid.uuid4())
    
    # 构建配置文件内容
    # Construct configuration dictionary
    config_dict = config.dict()
    
    # 转换算法参数格式，以匹配 index_selection_evaluation 的要求
    # 这里的参数应该是一个列表，或者单个值。如果是单个值，我们的 run 脚本也能处理，
    # 但根据 example_configs，通常是一个列表来表示多个实验配置。
    # 这里我们简化为单次运行。
    for algo in config_dict["algorithms"]:
        # 确保参数是单个值而不是列表，除非用户想跑多个配置（这里暂不支持复杂网格搜索）
        pass

    # 保存临时配置文件
    config_filename = f"config_{task_id}.json"
    config_path = os.path.join(TEMP_CONFIG_DIR, config_filename)
    
    with open(config_path, "w") as f:
        json.dump(config_dict, f, indent=4)
    
    logger.info(f"Starting experiment {task_id} with config: {config_path}")
    task_manager.add_log(f"INFO: Starting experiment with ID: {task_id}")
    task_manager.add_log(f"INFO: Configuration saved to {config_path}")

    # 异步启动子进程
    asyncio.create_task(execute_algorithm(task_id, config_path))
    
    return {"task_id": task_id, "message": "Experiment started successfully"}

async def execute_algorithm(task_id: str, config_path: str):
    """
    后台执行算法并在 WebSocket 推送日志。
    Executes the algorithm in background and pushes logs via WebSocket.
    """
    cmd = ["python3", "-m", "selection", config_path]
    
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        task_manager.add_log(f"INFO: Command executed: {' '.join(cmd)}")
        
        # 并发读取 stdout 和 stderr
        async def read_stream(stream, prefix):
            while True:
                line = await stream.readline()
                if not line:
                    break
                decoded_line = line.decode().strip()
                if decoded_line:
                    task_manager.add_log(f"{prefix}: {decoded_line}")

        await asyncio.gather(
            read_stream(process.stdout, "STDOUT"),
            read_stream(process.stderr, "STDERR")
        )

        return_code = await process.wait()
        
        if return_code == 0:
            task_manager.add_log("SUCCESS: Experiment completed successfully.")
        else:
            task_manager.add_log(f"ERROR: Experiment failed with return code {return_code}.")
            
    except Exception as e:
        task_manager.add_log(f"ERROR: Exception during execution: {str(e)}")

@app.websocket("/ws/logs")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket 端点，用于实时日志传输。
    WebSocket endpoint for real-time log transmission.
    """
    await task_manager.connect(websocket)
    try:
        while True:
            # 保持连接活跃，也可以接收客户端消息（如“停止任务”）
            await websocket.receive_text()
    except WebSocketDisconnect:
        task_manager.disconnect(websocket)

# --- Existing Analysis APIs ---

@app.get("/api/files")
async def get_files():
    """获取所有结果 CSV 文件"""
    # 按修改时间排序
    files = glob.glob(os.path.join(RESULTS_DIR, "*.csv"))
    files.sort(key=os.path.getmtime, reverse=True)
    return [os.path.basename(f) for f in files]

@app.get("/api/data/{filename}")
async def get_data(filename: str):
    """读取并解析 CSV 结果文件"""
    filepath = os.path.join(RESULTS_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    
    try:
        # Read CSV with ; separator
        df = pd.read_csv(filepath, sep=';')
        
        # 已知列过滤
        known_cols = [
            'date', 'commit', 'algorithm name', 'parameters', 'scale factor', 'benchmark name', 'db system',
            'algorithm runtime', 'algorithm cost time', 'algorithm index creation time', 
            'algorithm created #indexes', '#indexes', 'index create time', 'memory consumption', 
            'cost requests', 'cache hits', 'indexed columns'
        ]
        
        query_cols = [c for c in df.columns if c not in known_cols and c.startswith('q')]
        
        results = []
        
        for _, row in df.iterrows():
            algo_name = row['algorithm name']
            params = row['parameters']
            
            entry = {
                'id': str(_),
                'algorithm': algo_name,
                'params': params,
                'runtime': row['algorithm runtime'] if not pd.isna(row['algorithm runtime']) else 0,
                'memory': row['memory consumption'] if not pd.isna(row['memory consumption']) else 0,
                'indexes': row['#indexes'] if not pd.isna(row['#indexes']) else 0,
                'cost_time': row['algorithm cost time'] if not pd.isna(row['algorithm cost time']) else 0,
                'queries': {}
            }
            
            total_query_runtime = 0
            total_query_cost = 0
            
            for q_col in query_cols:
                val = row[q_col]
                if pd.isna(val):
                    continue
                try:
                    if isinstance(val, str):
                        # 处理 JSON 格式的单元格数据
                        # Handle JSON formatted cell data
                        data = json.loads(val)
                        cost = data.get('Cost', 0)
                        runtimes = data.get('Runtimes', [])
                        
                        if isinstance(runtimes, list) and len(runtimes) > 0:
                            valid_runtimes = [r for r in runtimes if r is not None and r != 'null']
                            if valid_runtimes:
                                runtime = sum(valid_runtimes) / len(valid_runtimes)
                            else:
                                runtime = 0
                        else:
                            runtime = 0
                            
                        entry['queries'][q_col] = {
                            'cost': cost,
                            'runtime': runtime
                        }
                        
                        total_query_runtime += runtime
                        total_query_cost += cost
                except Exception:
                    pass
            
            entry['total_query_runtime'] = total_query_runtime
            entry['total_query_cost'] = total_query_cost
            results.append(entry)
            
        return {
            "data": results,
            "query_columns": query_cols
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/compare")
async def compare_algorithms(data: dict):
    """
    对比两个算法的性能，进行 T-Test 显著性分析。
    Compares performance of two algorithms using T-Test significance analysis.
    """
    items = data.get("data", [])
    algo1 = data.get("algo1")
    algo2 = data.get("algo2")
    metric = data.get("metric", "total_query_cost")
    
    group1 = [item[metric] for item in items if item['algorithm'] == algo1]
    group2 = [item[metric] for item in items if item['algorithm'] == algo2]
    
    if len(group1) < 2 or len(group2) < 2:
        return {"p_value": None, "significant": False, "message": "Not enough samples"}
    
    # 独立样本 T 检验
    t_stat, p_val = stats.ttest_ind(group1, group2, equal_var=False)
    
    return {
        "p_value": p_val,
        "t_statistic": t_stat,
        "significant": p_val < 0.05,
        "mean1": np.mean(group1),
        "mean2": np.mean(group2)
    }

if __name__ == "__main__":
    import uvicorn
    # 启动服务器
    uvicorn.run(app, host="0.0.0.0", port=8000)
