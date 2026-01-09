import itertools
import logging

from selection.index import Index
from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm
from selection.workload import Workload

# max_indexes: The algorithm stops as soon as it has selected #max_indexes indexes
# max_indexes: 算法一旦选择了 #max_indexes 个索引就会停止。
# max_indexes_naive: Number of indexes selected by a naive enumeration, see
#                    enumerate_naive() for further details.
# max_indexes_naive: 朴素枚举选择的索引数量，详见 enumerate_naive()。
# max_index_width: The number of columns an index can contain at maximum.
# max_index_width: 索引最多可以包含的列数。
DEFAULT_PARAMETERS = {
    "max_indexes": DEFAULT_PARAMETER_VALUES["max_indexes"],
    "max_indexes_naive": 2,
    "max_index_width": DEFAULT_PARAMETER_VALUES["max_index_width"],
}


# This algorithm resembles the index selection algorithm published in 1997 by Chaudhuri
# and Narasayya. Details can be found in the original paper:
# Surajit Chaudhuri, Vivek R. Narasayya: An Efficient Cost-Driven Index Selection
# Tool for Microsoft SQL Server. VLDB 1997: 146-155
#
# Please note, that this implementation does not reflect the behavior and performance
# of the original algorithm, which might be continuously enhanced and optimized.
# 该算法类似于 Chaudhuri 和 Narasayya 在 1997 年发布的索引选择算法。
# 详细信息可以在原始论文中找到：
# Surajit Chaudhuri, Vivek R. Narasayya: An Efficient Cost-Driven Index Selection
# Tool for Microsoft SQL Server. VLDB 1997: 146-155
#
# 请注意，此实现并不反映原始算法的行为和性能，原始算法可能会不断增强和优化。
class AutoAdminAlgorithm(SelectionAlgorithm):
    """
    AutoAdmin Algorithm (Iterative approach).
    
    This algorithm resembles the Microsoft AutoAdmin approach. It iteratively selects the best indexes by:
    1. Identifying potential indexes.
    2. Selecting candidates for each query.
    3. Enumerating combinations (naively for small sets, greedily for larger sets).
    4. Creating multi-column indexes from the selected ones and repeating the process.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Identify Potential Indexes];
        B --> C{Loop Width from 1 to Max};
        C -- Next Width --> D[Select Index Candidates per Query];
        D --> E[Enumerate Combinations];
        E --> F{Number of Indexes > Naive Limit?};
        F -- No --> G[Enumerate Naive];
        F -- Yes --> H[Enumerate Greedy];
        G --> I[Update Selected Indexes];
        H --> I;
        I --> J{Is Last Iteration?};
        J -- No --> K[Create Multi-column Indexes];
        K --> L[Update Potential Indexes];
        L --> C;
        J -- Yes --> M[Return Selected Indexes];
        M --> N[End];
    ```
    """
    def __init__(self, database_connector, parameters):
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        self.max_indexes = self.parameters["max_indexes"]
        self.max_indexes_naive = min(
            self.parameters["max_indexes_naive"], self.max_indexes
        )
        self.max_index_width = self.parameters["max_index_width"]

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the AutoAdmin iterative approach.
        使用 AutoAdmin 迭代方法计算最佳索引。
        """
        logging.info("Calculating best indexes AutoAdmin")
        logging.info("Parameters: " + str(self.parameters))

        if self.max_indexes == 0:
            return []

        # Set potential indexes for first iteration
        # 为第一次迭代设置潜在索引
        potential_indexes = workload.potential_indexes()
        
        # Iterate over possible index widths
        # 遍历可能的索引宽度
        for current_max_index_width in range(1, self.max_index_width + 1):
            # Select candidates based on current potential indexes.
            # 基于当前潜在索引选择候选索引。
            candidates = self.select_index_candidates(workload, potential_indexes)
            
            # Choose the best combination from candidates.
            # 从候选索引中选择最佳组合。
            indexes = self.enumerate_combinations(workload, candidates)
            assert indexes <= candidates, "Indexes must be a subset of candidate indexes"

            if current_max_index_width < self.max_index_width:
                # Update potential indexes for the next iteration
                # 为下一次迭代更新潜在索引
                # Create multi-column indexes from the selected ones.
                # 从选定的索引创建多列索引。
                potential_indexes = indexes | self.create_multicolumn_indexes(
                    workload, indexes
                )
        return indexes

    def select_index_candidates(self, workload, potential_indexes):
        """
        Selects relevant candidates for each query in the workload.
        为工作负载中的每个查询选择相关的候选索引。
        """
        candidates = set()

        for query in workload.queries:
            logging.debug(f"Find candidates for query\t{query}...")
            # Create a workload consisting of one query
            # 创建一个只包含一个查询的工作负载
            query_workload = Workload([query])
            indexes = self._potential_indexes_for_query(query, potential_indexes)
            # Find best combination for this single query to prune search space.
            # 为此单个查询找到最佳组合以修剪搜索空间。
            candidates |= self.enumerate_combinations(query_workload, indexes)

        logging.info(
            f"Number of candidates: {len(candidates)}\n" f"Candidates: {candidates}"
        )
        return candidates

    def _potential_indexes_for_query(self, query, potential_indexes):
        """
        Filters potential indexes that are relevant to a specific query.
        过滤与特定查询相关的潜在索引。
        """
        indexes = set()
        for index in potential_indexes:
            # The leading index column must be referenced by the query
            # 索引的前导列必须被查询引用
            if index.columns[0] in query.columns:
                indexes.add(index)
        return indexes

    def enumerate_combinations(self, workload, candidate_indexes):
        """
        Enumerates combinations of indexes to find the best set.
        枚举索引组合以找到最佳集合。
        """
        log_out = (
            f"Start Enumeration\n"
            f"\tNumber of candidate indexes: {len(candidate_indexes)}\n"
            f"\tNumber of indexes to be selected: {self.max_indexes}"
        )
        logging.debug(log_out)

        # Naive enumeration for a small number of indexes
        # 对少量索引进行朴素枚举
        # This acts as a base solution.
        # 这作为基础解决方案。
        number_indexes_naive = min(self.max_indexes_naive, len(candidate_indexes))
        current_indexes, costs = self.enumerate_naive(
            workload, candidate_indexes, number_indexes_naive
        )

        log_out = (
            f"lowest cost (naive): {costs}\n"
            f"\tlowest cost indexes (naive): {current_indexes}"
        )
        logging.debug(log_out)

        # Greedy enumeration for larger number of indexes
        # 对大量索引进行贪婪枚举
        # Extend the naive solution greedily.
        # 贪婪地扩展朴素解决方案。
        number_indexes = min(self.max_indexes, len(candidate_indexes))
        indexes, costs = self.enumerate_greedy(
            workload,
            current_indexes,
            costs,
            candidate_indexes - current_indexes,
            number_indexes,
        )

        log_out = (
            f"lowest cost (greedy): {costs}\n"
            f"\tlowest cost indexes (greedy): {indexes}\n"
            f"(greedy): number indexes {len(indexes)}\n"
        )
        logging.debug(log_out)

        return set(indexes)

    def enumerate_naive(self, workload, candidate_indexes, number_indexes_naive):
        """
        Naively enumerates all combinations up to a limit.
        朴素地枚举所有组合直到达到限制。
        """
        lowest_cost_indexes = set()
        lowest_cost = None

        # Iterate over all combinations of indexes up to number_indexes_naive
        # 遍历所有索引组合，直到 number_indexes_naive
        for number_of_indexes in range(1, number_indexes_naive + 1):
            for index_combination in itertools.combinations(
                candidate_indexes, number_of_indexes
            ):
                cost = self._simulate_and_evaluate_cost(workload, index_combination)
                if not lowest_cost or cost < lowest_cost:
                    lowest_cost_indexes = index_combination
                    lowest_cost = cost

        return set(lowest_cost_indexes), lowest_cost

    def enumerate_greedy(
        self,
        workload,
        current_indexes,
        current_costs,
        candidate_indexes,
        number_indexes,
    ):
        """
        Greedily adds the best index to the current set.
        贪婪地将最佳索引添加到当前集合。
        """
        assert (
            current_indexes & candidate_indexes == set()
        ), "Intersection of current and candidate indexes must be empty"
        if len(current_indexes) >= number_indexes:
            return current_indexes, current_costs

        # (index, cost)
        best_index = (None, None)

        logging.debug(f"Searching in {len(candidate_indexes)} indexes")

        # Evaluate adding each candidate index to the current set
        # 评估将每个候选索引添加到当前集合
        for index in candidate_indexes:
            cost = self._simulate_and_evaluate_cost(workload, current_indexes | {index})
            if not best_index[0] or cost < best_index[1]:
                best_index = (index, cost)
        
        # If adding the best index reduces cost, add it and recurse
        # 如果添加最佳索引降低了成本，则将其添加并递归
        if best_index[0] and best_index[1] < current_costs:
            current_indexes.add(best_index[0])
            candidate_indexes.remove(best_index[0])
            current_costs = best_index[1]

            logging.debug(f"Additional best index found: {best_index}")

            return self.enumerate_greedy(
                workload,
                current_indexes,
                current_costs,
                candidate_indexes,
                number_indexes,
            )
        return current_indexes, current_costs

    def _simulate_and_evaluate_cost(self, workload, indexes):
        """
        Calculates the cost of the workload with the given indexes.
        计算具有给定索引的工作负载的成本。
        """
        cost = self.cost_evaluation.calculate_cost(workload, indexes, store_size=True)
        return round(cost, 2)

    def create_multicolumn_indexes(self, workload, indexes):
        """
        Creates multi-column indexes by extending existing indexes with other indexable columns.
        通过用其他可索引列扩展现有索引来创建多列索引。
        """
        multicolumn_candidates = set()
        for index in indexes:
            # Extend the index with all indexable columns of the same table,
            # that are not already part of the index
            # 用同一表中尚未成为索引一部分的所有可索引列扩展索引
            for column in (
                set(index.table().columns) & set(workload.indexable_columns())
            ) - set(index.columns):
                multicolumn_candidates.add(Index(index.columns + (column,)))
        return multicolumn_candidates
