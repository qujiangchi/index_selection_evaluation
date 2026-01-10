import itertools
import logging
import math
import time
import json

from selection.candidate_generation import (
    candidates_per_query,
    syntactically_relevant_indexes,
)
from selection.index import Index, index_merge
from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm
from selection.utils import get_utilized_indexes, indexes_by_table, mb_to_b

# budget_MB: The algorithm can utilize the specified storage budget in MB.
# budget_MB: 算法可以使用的指定存储预算（以 MB 为单位）。
# max_index_width: The number of columns an index can contain at maximum.
# max_index_width: 索引最多包含的列数。
# max_runtime_minutes: The algorithm is stopped either if all seeds are evaluated or
#                      when max_runtime_minutes is exceeded. Whatever happens first.
#                      In case of the latter, the current best solution is returned.
# max_runtime_minutes: 如果评估了所有种子或超过了 max_runtime_minutes，算法将停止。
#                      以先发生者为准。如果是后者，则返回当前最佳解决方案。
DEFAULT_PARAMETERS = {
    "budget_MB": DEFAULT_PARAMETER_VALUES["budget_MB"],
    "max_index_width": DEFAULT_PARAMETER_VALUES["max_index_width"],
    "max_runtime_minutes": 10,
}


# This algorithm is related to the DTA Anytime algorithm employed in SQL server.
# Details of the current version of the original algorithm are not published yet.
# See the documentation for a general description:
# https://docs.microsoft.com/de-de/sql/tools/dta/dta-utility?view=sql-server-ver15
#
# Please note, that this implementation does not reflect the behavior and performance
# of the original algorithm, which might be continuously enhanced and optimized.
# 该算法与 SQL Server 中使用的 DTA Anytime 算法有关。
# 原始算法当前版本的详细信息尚未公布。
# 一般描述请参见文档：
# https://docs.microsoft.com/de-de/sql/tools/dta/dta-utility?view=sql-server-ver15
#
# 请注意，此实现并不反映原始算法的行为和性能，原始算法可能会不断增强和优化。
class AnytimeAlgorithm(SelectionAlgorithm):
    """
    Anytime Algorithm for Index Selection.
    
    This algorithm iteratively improves the index configuration by starting with different "seeds" (initial configurations)
    and greedily adding the best index until the budget is full. It stops when the time limit is reached or all seeds are processed.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Generate Syntactically Relevant Candidates];
        B --> C[Get Utilized Indexes per Query];
        C --> D[Merge Indexes to Create New Candidates];
        D --> E[Filter Candidates > Budget];
        E --> F[Create Seeds from Candidates];
        F --> G[Sort Seeds];
        G --> H{Loop Seeds};
        H -- Seeds Remaining --> I[Evaluate Seed];
        I --> J[Enumerate Greedy];
        J --> K[Update Best Configuration];
        K --> L{Check Time Limit};
        L -- Time OK --> H;
        L -- Time Limit Exceeded --> M[Return Best Configuration];
        H -- No Seeds Left --> M;
        M --> N[End];
    ```
    """
    def __init__(self, database_connector, parameters=None):
        if parameters is None:
            parameters = {}
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        self.disk_constraint = mb_to_b(self.parameters["budget_MB"])
        self.max_index_width = self.parameters["max_index_width"]
        self.max_runtime_minutes = self.parameters["max_runtime_minutes"]

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Anytime algorithm.
        使用 Anytime 算法计算最佳索引。
        """
        logging.info("Calculating best indexes Anytime")

        # 1. Generate syntactically relevant candidates
        # 1. 生成语法相关的候选索引
        # These are indexes that could potentially be used by the queries in the workload.
        # 这些是工作负载中的查询可能使用的索引。
        candidates = candidates_per_query(
            workload,
            self.parameters["max_index_width"],
            candidate_generator=syntactically_relevant_indexes,
        )

        # 2. Obtain best (utilized) indexes per query
        # 2. 获取每个查询的最佳（利用的）索引
        # This step filters out candidates that are not actually used by the optimizer.
        # 此步骤过滤掉优化器实际未使用的候选索引。
        candidates, _ = get_utilized_indexes(workload, candidates, self.cost_evaluation)

        # 3. Merge indexes to create new candidates
        # 3. 合并索引以创建新的候选项
        # Combine existing candidates to form wider indexes that might be more beneficial.
        # 组合现有候选索引以形成可能更有益的更宽索引。
        self._add_merged_indexes(candidates)

        # 4. Remove candidates that cannot meet budget requirements
        # 4. 移除无法满足预算要求的候选项
        # Candidates larger than the total budget are useless.
        # 大于总预算的候选索引是无用的。
        seeds = []
        filtered_candidates = set()
        for candidate in candidates:
            if candidate.estimated_size > self.disk_constraint:
                continue

            # Each valid candidate becomes a seed for the greedy search.
            # 每个有效的候选索引都成为贪婪搜索的种子。
            seeds.append({candidate})
            filtered_candidates.add(candidate)

        # 5. For reproducible results, we sort the seeds and candidates
        # 5. 为了获得可重现的结果，我们要对种子和候选项进行排序
        seeds = sorted(seeds, key=lambda candidate: candidate)
        filtered_candidates = set(
            sorted(filtered_candidates, key=lambda candidate: candidate)
        )

        # Add an empty seed to start from scratch.
        # 添加一个空种子以从头开始。
        seeds.append(set())
        candidates = filtered_candidates

        start_time = time.time()
        self._progress_start_time = start_time
        best_configuration = (None, None)
        
        # 6. Iterate over seeds to find the best configuration
        # 6. 遍历种子以找到最佳配置
        for i, seed in enumerate(seeds):
            logging.info(f"Seed {i + 1} from {len(seeds)}")
            # Prepare candidates for this iteration (exclude seed indexes).
            # 为此迭代准备候选索引（排除种子索引）。
            candidates_copy = candidates.copy()
            candidates_copy -= seed
            
            # Evaluate the cost of the seed configuration.
            # 评估种子配置的成本。
            current_costs = self._simulate_and_evaluate_cost(workload, seed)
            
            # 7. Use greedy approach to select additional indexes
            # 7. 使用贪婪方法选择额外的索引
            # Add indexes one by one until budget is exhausted or no improvement.
            # 逐个添加索引，直到预算耗尽或没有改进。
            indexes, costs = self.enumerate_greedy(
                workload, seed, current_costs, candidates_copy, math.inf
            )
            
            # Update the global best configuration if found.
            # 如果找到，更新全局最佳配置。
            if best_configuration[0] is None or costs < best_configuration[1]:
                best_configuration = (indexes, costs)

            # Check time constraints.
            # 检查时间限制。
            current_time = time.time()
            consumed_time = current_time - start_time
            if consumed_time > self.max_runtime_minutes * 60:
                logging.info(
                    f"Stopping after {i + 1} seeds because of timing constraints."
                )
                break
            else:
                logging.debug(
                    f"Current best: {best_configuration[1]} after {consumed_time}s."
                )

            try:
                print(
                    json.dumps(
                        {
                            "event": "anytime_seed_done",
                            "seed_index": i + 1,
                            "elapsed": round(consumed_time, 3),
                            "best_cost": best_configuration[1],
                            "indexes": len(best_configuration[0]) if best_configuration[0] else 0,
                        }
                    )
                )
            except Exception:
                pass

        indexes = best_configuration[0]
        return list(indexes)

    def _add_merged_indexes(self, indexes):
        """
        Merges pairs of indexes on the same table to create wider indexes.
        合并同一表上的索引对以创建更宽的索引。
        """
        # Group indexes by table
        # 按表分组索引
        index_table_dict = indexes_by_table(indexes)
        for table in index_table_dict:
            # Try to merge pairs of indexes on the same table
            # 尝试合并同一表上的索引对
            for index1, index2 in itertools.permutations(index_table_dict[table], 2):
                merged_index = index_merge(index1, index2)
                # If merged index exceeds max width, truncate it
                # 如果合并后的索引超过最大宽度，则截断它
                if len(merged_index.columns) > self.max_index_width:
                    new_columns = merged_index.columns[: self.max_index_width]
                    merged_index = Index(new_columns)
                if merged_index not in indexes:
                    self.cost_evaluation.estimate_size(merged_index)
                    indexes.add(merged_index)

    # based on AutoAdminAlgorithm
    # 基于 AutoAdminAlgorithm
    def enumerate_greedy(
        self,
        workload,
        current_indexes,
        current_costs,
        candidate_indexes,
        number_indexes,
    ):
        """
        Greedily adds indexes to the current configuration.
        贪婪地将索引添加到当前配置中。
        """
        assert (
            current_indexes & candidate_indexes == set()
        ), "Intersection of current and candidate indexes must be empty"
        # Check if we have reached the maximum number of indexes (if specified).
        # 检查是否已达到最大索引数（如果指定）。
        if len(current_indexes) >= number_indexes:
            return current_indexes, current_costs

        # (index, cost)
        best_index = (None, None)

        logging.debug(f"Searching in {len(candidate_indexes)} indexes")

        # Evaluate each candidate index
        # 评估每个候选索引
        for index in candidate_indexes:
            # Check if adding this index exceeds the budget.
            # 检查添加此索引是否超过预算。
            if (
                sum(idx.estimated_size for idx in current_indexes | {index})
                > self.disk_constraint
            ):
                # index configuration is too large
                # 索引配置太大
                continue
            
            # Evaluate cost with the new index added.
            # 评估添加新索引后的成本。
            cost = self._simulate_and_evaluate_cost(workload, current_indexes | {index})

            # Keep track of the index that provides the lowest cost.
            # 跟踪提供最低成本的索引。
            if not best_index[0] or cost < best_index[1]:
                best_index = (index, cost)
        
        # If a beneficial index is found, add it and continue recursively.
        # 如果找到有益的索引，则将其添加并递归继续。
        if best_index[0] and best_index[1] < current_costs:
            current_indexes.add(best_index[0])
            candidate_indexes.remove(best_index[0])
            current_costs = best_index[1]

            logging.debug(f"Additional best index found: {best_index}")

            try:
                print(
                    json.dumps(
                        {
                            "event": "anytime_progress",
                            "elapsed": round(time.time() - getattr(self, "_progress_start_time", time.time()), 3),
                            "best_cost": current_costs,
                            "indexes": len(current_indexes),
                        }
                    )
                )
            except Exception:
                pass

            return self.enumerate_greedy(
                workload,
                current_indexes,
                current_costs,
                candidate_indexes,
                number_indexes,
            )
        return current_indexes, current_costs

    # copied from AutoAdminAlgorithm
    # 从 AutoAdminAlgorithm 复制
    def _simulate_and_evaluate_cost(self, workload, indexes):
        """
        Simulates the index configuration and calculates the workload cost.
        模拟索引配置并计算工作负载成本。
        """
        cost = self.cost_evaluation.calculate_cost(workload, indexes, store_size=True)
        return round(cost, 2)
