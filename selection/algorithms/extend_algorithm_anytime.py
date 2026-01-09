import logging
import time

from selection.index import Index
from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm
from selection.utils import b_to_mb, mb_to_b

# budget_MB: The algorithm can utilize the specified storage budget in MB.
# budget_MB: 算法可以使用的指定存储预算（以 MB 为单位）。
# max_index_width: The number of columns an index can contain at maximum.
# max_index_width: 索引最多可以包含的列数。
# min_cost_improvement: The value of the relative improvement that must be realized by a
#                       new configuration to be selected.
# min_cost_improvement: 新配置必须实现的相对改进值才能被选中。
# The algorithm stops if either the budget is exceeded or no further beneficial
# configurations can be found.
# 如果超出预算或找不到更多有益的配置，算法将停止。
# By default max_runtime_minutes, is set to a complete day because usually, we don't
# want this algorithm to be stopped by time constraints.
# 默认情况下，max_runtime_minutes 设置为一整天，因为通常我们不希望此算法因时间限制而停止。
DEFAULT_PARAMETERS = {
    "budget_MB": DEFAULT_PARAMETER_VALUES["budget_MB"],
    "max_index_width": DEFAULT_PARAMETER_VALUES["max_index_width"],
    "min_cost_improvement": 1.003,
    "max_runtime_minutes": 60 * 24,
}


# This algorithm is a reimplementation of the Extend heuristic published by Schlosser,
# Kossmann, and Boissier in 2019.
# Details can be found in the original paper:
# Rainer Schlosser, Jan Kossmann, Martin Boissier: Efficient Scalable
# Multi-attribute Index Selection Using Recursive Strategies. ICDE 2019: 1238-1249
# IMPORTANT: This version has been adapted to also offer anytime
# capabilities similar to anytime_algorithm.py.
# 该算法是 Schlosser, Kossmann 和 Boissier 在 2019 年发布的 Extend 启发式算法的重新实现。
# 详细信息可以在原始论文中找到：
# Rainer Schlosser, Jan Kossmann, Martin Boissier: Efficient Scalable
# Multi-attribute Index Selection Using Recursive Strategies. ICDE 2019: 1238-1249
# 重要提示：此版本已经过调整，可以提供类似于 anytime_algorithm.py 的 anytime 功能。
class ExtendAlgorithmAnytime(SelectionAlgorithm):
    """
    Extend Heuristic Algorithm (Anytime Version).
    
    This is an anytime version of the Extend Heuristic. It iteratively extends index candidates 
    while monitoring the runtime. If the runtime limit is exceeded, it returns the current best solution.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Initialize Candidates and Timer];
        B --> C[Initialize Current Index Combination];
        C --> D{Loop Indefinitely};
        D --> E[Get Candidates Fitting Budget];
        E --> F[Evaluate Single Column Candidates (Check Time)];
        F --> G[Attach Extension Attributes to Indexes (Check Time)];
        G --> H{Benefit/Size Ratio > 0?};
        H -- Yes --> I[Update Best Combination];
        I --> J[Update Current Cost];
        H -- No --> K[Break Loop];
        J --> D;
        F -- Time Limit --> L[Return Current Best];
        G -- Time Limit --> L;
        K --> L;
        L --> M[End];
    ```
    """
    def __init__(self, database_connector, parameters=None):
        if parameters is None:
            parameters = {}
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        self.budget = mb_to_b(self.parameters["budget_MB"])
        self.max_index_width = self.parameters["max_index_width"]
        self.workload = None
        self.min_cost_improvement = self.parameters["min_cost_improvement"]

        self.max_runtime_minutes = self.parameters["max_runtime_minutes"]

    def _should_stop_due_to_time(self):
        """
        Checks if the algorithm should stop due to the time constraint.
        检查算法是否应因时间限制而停止。
        """
        current_time = time.time()
        consumed_time = current_time - self.start_time
        if consumed_time > self.max_runtime_minutes * 60:
            logging.debug(
                f"Stopping because of timing constraints. "
                f"Time: {consumed_time / 60:.2f} minutes."
            )

            return True

        return False

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Anytime Extend heuristic.
        使用 Anytime Extend 启发式算法计算最佳索引。
        """
        logging.info("Calculating best indexes Extend")

        self.start_time = time.time()

        self.workload = workload
        single_attribute_index_candidates = self.workload.potential_indexes()
        extension_attribute_candidates = single_attribute_index_candidates.copy()

        # Current index combination
        # 当前索引组合
        index_combination = []
        index_combination_size = 0
        # Best index combination during evaluation step
        # 评估步骤中的最佳索引组合
        best = {"combination": [], "benefit_to_size_ratio": 0, "cost": None}

        current_cost = self.cost_evaluation.calculate_cost(
            self.workload, index_combination, store_size=True
        )
        self.initial_cost = current_cost

        # Breaking when no cost improvement
        # 当没有成本改进时中断
        while True:
            # Filter candidates that fit within the remaining budget.
            # 过滤掉不符合剩余预算的候选索引。
            single_attribute_index_candidates = self._get_candidates_within_budget(
                index_combination_size, single_attribute_index_candidates
            )
            for candidate in single_attribute_index_candidates:
                # Only single column index generation
                # 仅生成单列索引
                if candidate not in index_combination:
                    self._evaluate_combination(
                        index_combination + [candidate], best, current_cost
                    )

                # Check time limit inside the loop.
                # 在循环内检查时间限制。
                if self._should_stop_due_to_time() is True:
                    return index_combination

            for attribute in extension_attribute_candidates:
                # Multi column indexes are generated by attaching columns
                # to existing indexes
                # 通过将列附加到现有索引来生成多列索引
                self._attach_to_indexes(index_combination, attribute, best, current_cost)

                # Check time limit inside the loop.
                # 在循环内检查时间限制。
                if self._should_stop_due_to_time() is True:
                    return index_combination

            if best["benefit_to_size_ratio"] <= 0:
                break

            index_combination = best["combination"]
            index_combination_size = sum(
                index.estimated_size for index in index_combination
            )
            logging.debug(
                "Add index. Current cost savings: "
                f"{(1 - best['cost'] / current_cost) * 100:.3f}, "
                f"initial {(1 - best['cost'] / self.initial_cost) * 100:.3f}. "
                f"Current storage: {index_combination_size:.2f}"
            )

            best["benefit_to_size_ratio"] = 0
            current_cost = best["cost"]

        return index_combination

    def _attach_to_indexes(self, index_combination, attribute, best, current_cost):
        """
        Tries to attach an attribute to existing indexes in the combination to create wider indexes.
        尝试将属性附加到组合中的现有索引以创建更宽的索引。
        """
        assert (
            attribute.is_single_column() is True
        ), "Attach to indexes called with multi column index"

        for position, index in enumerate(index_combination):
            if len(index.columns) >= self.max_index_width:
                continue
            if index.appendable_by(attribute):
                new_index = Index(index.columns + attribute.columns)
                if new_index in index_combination:
                    continue
                new_combination = index_combination.copy()
                # We don't replace, but del and append to keep track of the append order
                # 我们不替换，而是删除并追加以跟踪追加顺序
                del new_combination[position]
                new_combination.append(new_index)
                self._evaluate_combination(
                    new_combination,
                    best,
                    current_cost,
                    index_combination[position].estimated_size,
                )

    def _get_candidates_within_budget(self, index_combination_size, candidates):
        """
        Filters candidates that fit within the budget constraint.
        过滤符合预算限制的候选索引。
        """
        new_candidates = []
        for candidate in candidates:
            if (candidate.estimated_size is None) or (
                candidate.estimated_size + index_combination_size <= self.budget
            ):
                new_candidates.append(candidate)
        return new_candidates

    def _evaluate_combination(
        self, index_combination, best, current_cost, old_index_size=0
    ):
        """
        Evaluates a potential index combination and updates the best solution if it's better.
        评估潜在的索引组合，如果更好则更新最佳解决方案。
        """
        cost = self.cost_evaluation.calculate_cost(
            self.workload, index_combination, store_size=True
        )
        if (cost * self.min_cost_improvement) >= current_cost:
            return
        benefit = current_cost - cost
        new_index = index_combination[-1]
        new_index_size_difference = new_index.estimated_size - old_index_size
        assert new_index_size_difference != 0, "Index size difference should not be 0!"

        ratio = benefit / new_index_size_difference

        total_size = sum(index.estimated_size for index in index_combination)

        if ratio > best["benefit_to_size_ratio"] and total_size <= self.budget:
            logging.debug(
                f"new best cost and size: {cost}\t" f"{b_to_mb(total_size):.2f}MB"
            )
            best["combination"] = index_combination
            best["benefit_to_size_ratio"] = ratio
            best["cost"] = cost
