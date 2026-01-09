import itertools
import logging

from selection.candidate_generation import (
    candidates_per_query,
    syntactically_relevant_indexes,
)
from selection.index import Index, index_merge, index_split
from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm
from selection.utils import get_utilized_indexes, indexes_by_table, mb_to_b

# allowed_transformations: The algorithm transforms index configurations. Via this
#                          parameter, the allowed transformations can be chosen.
#                          In the original paper, 5 transformations are documented.
#                          Except for "Promotion to clustered" all transformations are
#                          implemented and part of the algorithm's default configuration.
# allowed_transformations: 算法转换索引配置。通过此参数，可以选择允许的转换。
#                          在原始论文中，记录了 5 种转换。
#                          除了 "Promotion to clustered" 之外，所有转换都已实现，并且是算法默认配置的一部分。
# budget_MB: The algorithm can utilize the specified storage budget in MB.
# budget_MB: 算法可以使用的指定存储预算（以 MB 为单位）。
# max_index_width: The number of columns an index can contain at maximum.
# max_index_width: 索引最多可以包含的列数。
DEFAULT_PARAMETERS = {
    "allowed_transformations": ["splitting", "merging", "prefixing", "removal"],
    "budget_MB": DEFAULT_PARAMETER_VALUES["budget_MB"],
    "max_index_width": DEFAULT_PARAMETER_VALUES["max_index_width"],
}


# This algorithm is a reimplementation of Bruno's and Chaudhuri's relaxation-based
# approach to physical database design.
# Details can be found in the original paper:
# Nicolas Bruno, Surajit Chaudhuri: Automatic Physical Database Tuning:
# A Relaxation-based Approach. SIGMOD Conference 2005: 227-238
# 该算法是 Bruno 和 Chaudhuri 基于松弛的物理数据库设计方法的重新实现。
# 详细信息可以在原始论文中找到：
# Nicolas Bruno, Surajit Chaudhuri: Automatic Physical Database Tuning:
# A Relaxation-based Approach. SIGMOD Conference 2005: 227-238
class RelaxationAlgorithm(SelectionAlgorithm):
    """
    Relaxation Algorithm.
    
    This algorithm uses a relaxation-based approach. It starts with an optimal configuration for each query 
    (which likely exceeds the storage budget) and iteratively relaxes it by applying transformations 
    (splitting, merging, prefixing, removal) to reduce storage size with minimal penalty until the budget is met.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Generate Syntactically Relevant Candidates];
        B --> C[Get Utilized Indexes per Query];
        C --> D[Initialize Current Configuration CP];
        D --> E{CP Size > Budget?};
        E -- Yes --> F[Identify Possible Transformations];
        F --> G[Evaluate Transformations];
        G --> H[Select Transformation with Lowest Penalty];
        H --> I[Update CP with Best Transformation];
        I --> E;
        E -- No --> J[Return CP];
        J --> K[End];
    ```
    """
    def __init__(self, database_connector, parameters=None):
        if parameters is None:
            parameters = {}
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        self.disk_constraint = mb_to_b(self.parameters["budget_MB"])
        self.transformations = self.parameters["allowed_transformations"]
        self.max_index_width = self.parameters["max_index_width"]
        assert set(self.transformations) <= {
            "splitting",
            "merging",
            "prefixing",
            "removal",
        }

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Relaxation algorithm.
        使用松弛算法计算最佳索引。
        """
        logging.info("Calculating best indexes Relaxation")

        # 1. Generate syntactically relevant candidates
        # 1. 生成语法相关的候选索引
        candidates = candidates_per_query(
            workload,
            self.parameters["max_index_width"],
            candidate_generator=syntactically_relevant_indexes,
        )

        # 2. Obtain best (utilized) indexes per query
        # 2. 获取每个查询的最佳（利用的）索引
        # This forms the starting configuration which is optimal but likely too large.
        # 这构成了起始配置，它是最佳的，但可能太大。
        candidates, _ = get_utilized_indexes(workload, candidates, self.cost_evaluation)

        # CP in Figure 5
        # 图 5 中的 CP (Current Configuration)
        cp = candidates.copy()
        cp_size = sum(index.estimated_size for index in cp)
        cp_cost = self.cost_evaluation.calculate_cost(workload, cp, store_size=True)
        
        # 3. Iteratively relax the configuration until it fits the budget.
        # 3. 迭代地放松配置，直到它符合预算。
        while cp_size > self.disk_constraint:
            logging.debug(
                f"Size of current configuration: {cp_size}. "
                f"Budget: {self.disk_constraint}."
            )

            # Pick a configuration that can be relaxed
            # TODO: Currently only one is considered
            # 选择一个可以放松的配置
            # TODO：目前只考虑一个

            # Relax the configuration
            # 放松配置
            best_relaxed = None
            best_relaxed_size = None
            lowest_relaxed_penalty = None

            cp_by_table = indexes_by_table(cp)

            # Evaluate all allowed transformations.
            # 评估所有允许的转换。
            for transformation in self.transformations:
                for (
                    relaxed,
                    relaxed_storage_savings,
                ) in self._configurations_by_transformation(
                    cp, cp_by_table, transformation
                ):
                    relaxed_cost = self.cost_evaluation.calculate_cost(
                        workload, relaxed, store_size=True
                    )
                    # Note, some transformations could also decrease the cost,
                    # indicated by a negative value
                    # 注意，某些转换也可能降低成本，由负值表示
                    relaxed_cost_increase = relaxed_cost - cp_cost

                    if relaxed_storage_savings <= 0:
                        # Some transformations could increase or not affect the storage
                        # consumption. For termination of the algorithm, the storage
                        # savings must be positive
                        # 某些转换可能会增加或不影响存储消耗。
                        # 为了终止算法，存储节省必须为正值
                        continue
                    relaxed_considered_storage_savings = min(
                        relaxed_storage_savings, cp_size - self.disk_constraint
                    )

                    # Calculate penalty for this transformation.
                    # 计算此转换的惩罚。
                    if relaxed_cost_increase < 0:
                        # For a (fixed) cost decrease (indicated by a negative value
                        # for relaxed_cost_increase), higher storage savings produce
                        # a lower penalty
                        # 对于（固定的）成本降低（由 relaxed_cost_increase 的负值表示），
                        # 更高的存储节省会产生更低的惩罚
                        relaxed_penalty = relaxed_cost_increase * relaxed_storage_savings
                    else:
                        relaxed_penalty = (
                            relaxed_cost_increase / relaxed_considered_storage_savings
                        )
                    
                    # Keep track of the best transformation (lowest penalty).
                    # 跟踪最佳转换（最低惩罚）。
                    if best_relaxed is None or relaxed_penalty < lowest_relaxed_penalty:
                        # set new best relaxed configuration
                        # 设置新的最佳松弛配置
                        best_relaxed = relaxed
                        best_relaxed_size = cp_size - relaxed_considered_storage_savings
                        lowest_relaxed_penalty = relaxed_penalty

            cp = best_relaxed
            cp_size = best_relaxed_size

        return list(cp)

    def _configurations_by_transformation(
        self, input_configuration, input_configuration_by_table, transformation
    ):
        """
        Generates relaxed configurations based on the specified transformation type.
        根据指定的转换类型生成松弛配置。
        """
        if transformation == "prefixing":
            for index in input_configuration:
                for prefix in index.prefixes():
                    relaxed = input_configuration.copy()
                    relaxed.remove(index)
                    relaxed_storage_savings = index.estimated_size
                    if prefix not in relaxed:
                        relaxed.add(prefix)
                        self.cost_evaluation.estimate_size(prefix)
                        relaxed_storage_savings -= prefix.estimated_size
                    yield relaxed, relaxed_storage_savings
        elif transformation == "removal":
            for index in input_configuration:
                relaxed = input_configuration.copy()
                relaxed.remove(index)
                yield relaxed, index.estimated_size
        elif transformation == "merging":
            for table in input_configuration_by_table:
                for index1, index2 in itertools.permutations(
                    input_configuration_by_table[table], 2
                ):
                    relaxed = input_configuration.copy()
                    merged_index = index_merge(index1, index2)
                    if len(merged_index.columns) > self.max_index_width:
                        new_columns = merged_index.columns[: self.max_index_width]
                        merged_index = Index(new_columns)

                    relaxed -= {index1, index2}
                    relaxed_storage_savings = (
                        index1.estimated_size + index2.estimated_size
                    )
                    if merged_index not in relaxed:
                        relaxed.add(merged_index)
                        self.cost_evaluation.estimate_size(merged_index)
                        relaxed_storage_savings -= merged_index.estimated_size
                    yield relaxed, relaxed_storage_savings
        elif transformation == "splitting":
            for table in input_configuration_by_table:
                for index1, index2 in itertools.permutations(
                    input_configuration_by_table[table], 2
                ):
                    relaxed = input_configuration.copy()
                    indexes_by_splitting = index_split(index1, index2)
                    if indexes_by_splitting is None:
                        # no splitting for index permutation possible
                        # 索引排列无法进行分割
                        continue
                    relaxed -= {index1, index2}
                    relaxed_storage_savings = (
                        index1.estimated_size + index2.estimated_size
                    )
                    for index in indexes_by_splitting - relaxed:
                        relaxed.add(index)
                        self.cost_evaluation.estimate_size(index)
                        relaxed_storage_savings -= index.estimated_size
                    yield relaxed, relaxed_storage_savings
