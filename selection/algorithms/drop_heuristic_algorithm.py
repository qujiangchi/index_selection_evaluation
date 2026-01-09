import logging

from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm

# max_indexes: The algorithm stops as soon as it has selected #max_indexes indexes
# max_indexes: 算法一旦选择了 #max_indexes 个索引就会停止
DEFAULT_PARAMETERS = {"max_indexes": DEFAULT_PARAMETER_VALUES["max_indexes"]}


# This algorithm is a reimplementation of the Drop heuristic proposed by Whang in 1985.
# Details can be found in the original paper:
# Kyu-Young Whang: Index Selection in Relational Databases. FODO 1985: 487-500
# 该算法是 Whang 在 1985 年提出的 Drop 启发式算法的重新实现。
# 详细信息可以在原始论文中找到：
# Kyu-Young Whang: Index Selection in Relational Databases. FODO 1985: 487-500
class DropHeuristicAlgorithm(SelectionAlgorithm):
    """
    Drop Heuristic Algorithm.
    
    This algorithm starts with a set of all potential indexes and iteratively drops the index 
    whose removal leads to the best intermediate solution (lowest cost) until the number of 
    remaining indexes satisfies the constraint.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Initialize Remaining Indexes with All Potential Indexes];
        B --> C{Number of Indexes > Max Indexes?};
        C -- Yes --> D[Iterate over Remaining Indexes];
        D --> E[Calculate Cost if Index Dropped];
        E --> F[Identify Index to Drop (Lowest Cost)];
        F --> G[Remove Index from Remaining Set];
        G --> C;
        C -- No --> H[Return Remaining Indexes];
        H --> I[End];
    ```
    """
    def __init__(self, database_connector, parameters=None):
        if parameters is None:
            parameters = {}
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Drop Heuristic algorithm.
        使用 Drop 启发式算法计算最佳索引。
        """
        assert (
            self.parameters["max_indexes"] > 0
        ), "Calling the DropHeuristic with max_indexes < 1 does not make sense."
        logging.info("Calculating best indexes (drop heuristic)")
        logging.info("Parameters: " + str(self.parameters))

        # remaining_indexes is initialized as set of all potential indexes
        # remaining_indexes 初始化为所有潜在索引的集合
        remaining_indexes = set(workload.potential_indexes())

        # Iterate until the number of indexes is reduced to the maximum allowed.
        # 迭代直到索引数量减少到允许的最大值。
        while len(remaining_indexes) > self.parameters["max_indexes"]:
            # Drop index that, when dropped, leads to lowest cost
            # 删除掉某个索引后，如果能导致最低的成本，则删除该索引
            lowest_cost = None
            index_to_drop = None
            for index in remaining_indexes:
                # Calculate cost of the workload without this specific index.
                # 计算没有此特定索引的工作负载成本。
                cost = self.cost_evaluation.calculate_cost(
                    workload, remaining_indexes - set([index])
                )
                if not lowest_cost or cost < lowest_cost:
                    lowest_cost, index_to_drop = cost, index
            
            # Remove the identified index.
            # 移除已识别的索引。
            remaining_indexes.remove(index_to_drop)
            logging.info(
                (
                    f"Dropping Index: {index_to_drop}. "
                    f"{len(remaining_indexes)} indexes remaining."
                )
            )

        return remaining_indexes
