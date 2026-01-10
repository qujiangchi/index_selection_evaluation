/**
 * Index Selection Evaluation Pro Dashboard - Core Logic
 * 采用 Vue 3 Composition API 构建，集成 ECharts 5 绘图引擎。
 * 包含：实时日志 WebSocket、算法运行提交、数据多维分析、统计显著性检验。
 */
const { createApp, ref, computed, onMounted, watch, nextTick } = Vue;

createApp({
    setup() {
        // --- 核心状态 ---
        const tabs = [
            { id: 'run', name: '全量实验运行 (Run)' },
            { id: 'overview', name: '数据总览 (Overview)' },
            { id: 'queries', name: '查询分析 (Queries)' },
            { id: 'compare', name: '显著性分析 (Significance)' },
            { id: 'visualization', name: '实时可视化 (Visualization)' }
        ];
        const currentTab = ref('run');
        const files = ref([]);
        const selectedFile = ref('');
        const rawData = ref([]);
        const queryColumns = ref([]);
        const loading = ref(false);
        const error = ref(null);
        
        // --- 运行实验相关状态 ---
        const options = ref({ benchmarks: [], algorithms: [] });
        const runConfig = ref({ benchmark_name: 'tpch', scale_factor: 0.001 });
        const selectedRunAlgos = ref([]);
        const algoParams = ref({});
        const isRunning = ref(false);
        const logs = ref([]);
        const logConsole = ref(null);
        const wsStatus = ref('disconnected');
        let socket = null;

        // --- 数据分析相关状态 ---
        const selectedAlgorithms = ref([]);
        const compareAlgo1 = ref('');
        const compareAlgo2 = ref('');
        const comparisonResult = ref(null);
        const costChart = ref(null);
        const runtimeChart = ref(null);
        const scatterChart = ref(null);
        const queryChart = ref(null);
        const anytimeChart = ref(null);
        const anytimeData = ref([]);
        let charts = {};

        // --- 1. WebSocket 日志管理 ---
        const connectWebSocket = () => {
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const wsUrl = `${protocol}//${window.location.host}/ws/logs`;
            
            socket = new WebSocket(wsUrl);
            
            socket.onopen = () => {
                wsStatus.value = 'connected';
                console.log("WebSocket connected");
            };
            
            socket.onmessage = (event) => {
                logs.value.push(event.data);
                // 自动滚动到底部
                nextTick(() => {
                    if (logConsole.value) {
                        logConsole.value.scrollTop = logConsole.value.scrollHeight;
                    }
                });

                try {
                    const txt = event.data || '';
                    if (txt.startsWith('STDOUT:')) {
                        const payload = txt.replace('STDOUT:', '').trim();
                        if (payload.startsWith('{')) {
                            const msg = JSON.parse(payload);
                            if (msg.event === 'anytime_progress') {
                                anytimeData.value.push([msg.elapsed, msg.best_cost]);
                                charts.anytime?.setOption({
                                    tooltip: { trigger: 'axis' },
                                    xAxis: { type: 'value', name: 'Elapsed (s)' },
                                    yAxis: { type: 'value', name: 'Best Cost' },
                                    series: [{ type: 'line', smooth: true, data: anytimeData.value, name: 'Anytime Best Cost', itemStyle: { color: '#4f46e5' } }]
                                });
                            }
                            if (msg.event === 'anytime_seed_done') {
                                // 可根据需要处理种子完成事件
                            }
                        }
                    }
                } catch (e) {}
                
                // 检测实验是否结束
                if (event.data.includes("SUCCESS:") || event.data.includes("ERROR:")) {
                    isRunning.value = false;
                    // 实验结束后刷新文件列表
                    loadFileList();
                }
            };
            
            socket.onclose = () => {
                wsStatus.value = 'disconnected';
                // 尝试重连
                setTimeout(connectWebSocket, 3000);
            };
        };

        const getLogClass = (log) => {
            if (log.includes("ERROR:")) return "text-red-400 font-bold";
            if (log.includes("SUCCESS:")) return "text-emerald-400 font-bold";
            if (log.includes("INFO:")) return "text-indigo-300";
            if (log.includes("STDERR:")) return "text-amber-300 opacity-80";
            return "text-slate-300";
        };

        const clearLogs = () => logs.value = [];

        // --- 2. 实验提交与选项加载 ---
        const loadOptions = async () => {
            try {
                const res = await fetch('/api/options');
                const data = await res.json();
                options.value = data;
                
                // 初始化算法参数默认值
                data.algorithms.forEach(algo => {
                    algoParams.value[algo.name] = {};
                    algo.parameters.forEach(p => {
                        algoParams.value[algo.name][p.name] = p.default;
                    });
                });
            } catch (e) {
                console.error("Failed to load options", e);
            }
        };

        const submitExperiment = async () => {
            if (selectedRunAlgos.value.length === 0) return;
            
            isRunning.value = true;
            clearLogs();
            
            const payload = {
                benchmark_name: runConfig.value.benchmark_name,
                scale_factor: runConfig.value.scale_factor,
                algorithms: selectedRunAlgos.value.map(name => ({
                    name: name,
                    parameters: algoParams.value[name]
                }))
            };

            try {
                const res = await fetch('/api/run', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await res.json();
                logs.value.push(`INFO: Task submitted. ID: ${data.task_id}`);
            } catch (e) {
                error.value = "Failed to submit experiment";
                isRunning.value = false;
            }
        };

        // --- 3. 数据加载与处理 ---
        const loadFileList = async () => {
            try {
                const res = await fetch('/api/files');
                files.value = await res.json();
                if (files.value.length > 0 && !selectedFile.value) {
                    selectedFile.value = files.value[0];
                    loadFile();
                }
            } catch (e) {
                error.value = "无法加载历史结果文件";
            }
        };

        const loadFile = async () => {
            if (!selectedFile.value) return;
            loading.value = true;
            error.value = null;
            try {
                const res = await fetch(`/api/data/${selectedFile.value}`);
                if (!res.ok) throw new Error('解析数据文件失败');
                const json = await res.json();
                rawData.value = json.data;
                queryColumns.value = json.query_columns;
                
                // 默认全选算法
                const algos = [...new Set(rawData.value.map(d => d.algorithm))];
                selectedAlgorithms.value = algos;
                compareAlgo1.value = algos[0] || '';
                compareAlgo2.value = algos[1] || algos[0] || '';
                
                nextTick(updateCharts);
            } catch (e) {
                error.value = e.message;
            } finally {
                loading.value = false;
            }
        };

        // --- 4. 计算属性 (KPIs) ---
        const uniqueAlgorithms = computed(() => [...new Set(rawData.value.map(d => d.algorithm))]);
        const filteredData = computed(() => rawData.value.filter(d => selectedAlgorithms.value.includes(d.algorithm)));
        
        const avgCost = computed(() => {
            if (!filteredData.value.length) return 0;
            return filteredData.value.reduce((sum, d) => sum + d.total_query_cost, 0) / filteredData.value.length;
        });

        const avgRuntime = computed(() => {
            if (!filteredData.value.length) return 0;
            return filteredData.value.reduce((sum, d) => sum + d.runtime, 0) / filteredData.value.length;
        });

        const avgMemory = computed(() => {
            if (!filteredData.value.length) return 0;
            return filteredData.value.reduce((sum, d) => sum + d.memory, 0) / filteredData.value.length;
        });

        const avgIndexes = computed(() => {
            if (!filteredData.value.length) return 0;
            return filteredData.value.reduce((sum, d) => sum + d.indexes, 0) / filteredData.value.length;
        });

        // --- 5. 图表渲染 (ECharts) ---
        const initCharts = () => {
            const commonTheme = {
                grid: { top: 40, right: 30, bottom: 50, left: 60 },
                textStyle: { fontFamily: 'Inter' }
            };
            if (costChart.value) charts.cost = echarts.init(costChart.value);
            if (runtimeChart.value) charts.runtime = echarts.init(runtimeChart.value);
            if (scatterChart.value) charts.scatter = echarts.init(scatterChart.value);
            if (queryChart.value) charts.query = echarts.init(queryChart.value);
            if (anytimeChart.value) charts.anytime = echarts.init(anytimeChart.value);
        };

        const updateCharts = () => {
            if (!filteredData.value.length) return;

            // 聚合算法数据
            const algoStats = {};
            filteredData.value.forEach(d => {
                if (!algoStats[d.algorithm]) {
                    algoStats[d.algorithm] = { cost: [], runtime: [], memory: [], queryCosts: {} };
                }
                algoStats[d.algorithm].cost.push(d.total_query_cost);
                algoStats[d.algorithm].runtime.push(d.runtime);
                algoStats[d.algorithm].memory.push(d.memory);
                
                for (const [q, s] of Object.entries(d.queries)) {
                    if (!algoStats[d.algorithm].queryCosts[q]) algoStats[d.algorithm].queryCosts[q] = [];
                    algoStats[d.algorithm].queryCosts[q].push(s.cost);
                }
            });

            const algos = Object.keys(algoStats);
            const costs = algos.map(a => algoStats[a].cost.reduce((x, y) => x + y, 0) / algoStats[a].cost.length);
            const runtimes = algos.map(a => algoStats[a].runtime.reduce((x, y) => x + y, 0) / algoStats[a].runtime.length);

            // 1. 代价对比图
            charts.cost?.setOption({
                tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
                xAxis: { type: 'category', data: algos, axisLabel: { rotate: 15 } },
                yAxis: { type: 'value', name: 'Avg Cost' },
                series: [{ data: costs, type: 'bar', name: 'Cost', itemStyle: { color: '#6366f1', borderRadius: [4, 4, 0, 0] } }]
            });

            // 2. 运行时间图
            charts.runtime?.setOption({
                tooltip: { trigger: 'axis' },
                xAxis: { type: 'category', data: algos, axisLabel: { rotate: 15 } },
                yAxis: { type: 'value', name: 'Runtime (s)' },
                series: [{ data: runtimes, type: 'bar', name: 'Runtime', itemStyle: { color: '#10b981', borderRadius: [4, 4, 0, 0] } }]
            });

            // 3. 散点分布图 (内存 vs 代价)
            const scatterSeries = algos.map(a => ({
                name: a, type: 'scatter', symbolSize: 12,
                data: algoStats[a].cost.map((c, i) => [algoStats[a].memory[i] / 1024 / 1024, c])
            }));
            charts.scatter?.setOption({
                tooltip: { trigger: 'item', formatter: (p) => `${p.seriesName}<br/>Mem: ${p.value[0].toFixed(2)}MB<br/>Cost: ${p.value[1].toFixed(2)}` },
                legend: { top: 10 },
                xAxis: { type: 'value', name: 'Memory (MB)' },
                yAxis: { type: 'value', name: 'Cost' },
                series: scatterSeries
            });

            // 4. 查询细节图
            const queries = queryColumns.value;
            const lineSeries = algos.map(a => ({
                name: a, type: 'line', smooth: true,
                data: queries.map(q => {
                    const c = algoStats[a].queryCosts[q] || [0];
                    return c.reduce((i, j) => i + j, 0) / c.length;
                })
            }));
            charts.query?.setOption({
                tooltip: { trigger: 'axis' },
                legend: { top: 0 },
                xAxis: { type: 'category', data: queries, axisLabel: { rotate: 45 } },
                yAxis: { type: 'value', name: 'Cost' },
                dataZoom: [{ type: 'slider', bottom: 10 }, { type: 'inside' }],
                series: lineSeries
            });
        };

        // --- 6. 显著性对比分析 ---
        const runComparison = async () => {
            if (!compareAlgo1.value || !compareAlgo2.value) return;
            try {
                const res = await fetch('/api/compare', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        data: rawData.value,
                        algo1: compareAlgo1.value,
                        algo2: compareAlgo2.value,
                        metric: 'total_query_cost'
                    })
                });
                comparisonResult.value = await res.json();
            } catch (e) {
                console.error("Significance analysis failed", e);
            }
        };

        // --- 7. 辅助函数 ---
        const formatNumber = (num) => {
            if (num === undefined || num === null) return '-';
            return num.toLocaleString(undefined, { maximumFractionDigits: 2 });
        };
        
        const toggleAlgo = (algo) => {
            const idx = selectedAlgorithms.value.indexOf(algo);
            if (idx > -1) selectedAlgorithms.value.splice(idx, 1);
            else selectedAlgorithms.value.push(algo);
        };

        const selectAllAlgos = () => {
            selectedAlgorithms.value = [...uniqueAlgorithms.value];
        };

        // --- 8. 生命周期与监听 ---
        onMounted(() => {
            loadFileList();
            loadOptions();
            connectWebSocket();
            nextTick(initCharts);
            window.addEventListener('resize', () => Object.values(charts).forEach(c => c.resize()));
        });

        watch(currentTab, (newTab) => {
            if (newTab !== 'run') {
                nextTick(() => {
                    Object.values(charts).forEach(c => c.resize());
                    updateCharts();
                });
            }
        });

        watch(selectedAlgorithms, () => nextTick(updateCharts), { deep: true });

        return {
            tabs, currentTab, files, selectedFile, loadFile,
            options, runConfig, selectedRunAlgos, algoParams, isRunning, logs, logConsole, wsStatus, submitExperiment, clearLogs, getLogClass,
            loading, error, uniqueAlgorithms, selectedAlgorithms, toggleAlgo, selectAllAlgos,
            avgCost, avgRuntime, avgMemory, avgIndexes,
            costChart, runtimeChart, scatterChart, queryChart, anytimeChart,
            compareAlgo1, compareAlgo2, comparisonResult, runComparison,
            formatNumber
        };
    }
}).mount('#app');
