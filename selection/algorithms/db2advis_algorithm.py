import logging
import random
import time

from selection.candidate_generation import (
    candidates_per_query,
    syntactically_relevant_indexes,
)
from selection.selection_algorithm import DEFAULT_PARAMETER_VALUES, SelectionAlgorithm
from selection.utils import get_utilized_indexes, mb_to_b

# budget_MB: The algorithm can utilize the specified storage budget in MB.
# budget_MB: 算法可以使用的指定存储预算（以 MB 为单位）。
# max_index_width: The number of columns an index can contain at maximum.
# max_index_width: 索引最多可以包含的列数。
# try_variations_seconds: Time spent in TryVariations phase. See the original paper
#                         for further details
# try_variations_seconds: 在 TryVariations 阶段花费的时间。更多详细信息请参见原始论文。
# try_variations_max_removals: Maximum number of index candidates that are remover per
#                              TryVariations step.
# try_variations_max_removals: 每个 TryVariations 步骤中移除的最大索引候选数。
# The algorithm stops if the budget & the time for the TryVariations phase are exceeded.
# 如果超出预算和 TryVariations 阶段的时间，算法将停止。
DEFAULT_PARAMETERS = {
    "budget_MB": DEFAULT_PARAMETER_VALUES["budget_MB"],
    "max_index_width": DEFAULT_PARAMETER_VALUES["max_index_width"],
    "try_variations_seconds": 10,
    "try_variations_max_removals": 4,
}


# This algorithm resembles the index selection algorithm published in 2000 by Valentin
# et al. Details can be found in the original paper:
# Gary Valentin, Michael Zuliani, Daniel C. Zilio, Guy M. Lohman, Alan Skelley:
# DB2 Advisor: An Optimizer Smart Enough to Recommend Its Own Indexes. ICDE 2000: 101-110
#
# Please note, that this implementation does not reflect the behavior and performance
# of the original algorithm, which might be continuously enhanced and optimized.
# 该算法类似于 Valentin 等人在 2000 年发布的索引选择算法。
# 详细信息可以在原始论文中找到：
# Gary Valentin, Michael Zuliani, Daniel C. Zilio, Guy M. Lohman, Alan Skelley:
# DB2 Advisor: An Optimizer Smart Enough to Recommend Its Own Indexes. ICDE 2000: 101-110
#
# 请注意，此实现并不反映原始算法的行为和性能，原始算法可能会不断增强和优化。
class DB2AdvisAlgorithm(SelectionAlgorithm):
    """
    DB2 Advisor Algorithm.
    
    This algorithm implements the DB2 Advisor approach. It works in several steps:
    1. Candidate generation.
    2. Candidate pruning by checking utilization.
    3. Calculation of index benefits.
    4. Merging of subsumed indexes.
    5. Selection of the best indexes fitting the budget.
    6. Variation phase to improve the selection by swapping indexes.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Generate Syntactically Relevant Candidates];
        B --> C[Get Utilized Indexes and Query Details];
        C --> D[Calculate Index Benefits per Candidate];
        D --> E[Combine Subsumed Indexes];
        E --> F[Select Indexes Fitting Budget];
        F --> G{Try Variations?};
        G -- Yes --> H[Swap Indexes Randomly];
        H --> I{Improvement Found?};
        I -- Yes --> J[Update Selection];
        I -- No --> K[Keep Selection];
        J --> L{Time Limit Reached?};
        K --> L;
        L -- No --> H;
        L -- Yes --> M[Return Selected Indexes];
        G -- No --> M;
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
        self.try_variations_seconds = self.parameters["try_variations_seconds"]
        self.try_variations_max_removals = self.parameters["try_variations_max_removals"]

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the DB2 Advisor algorithm.
        使用 DB2 Advisor 算法计算最佳索引。
        """
        logging.info("Calculating best indexes DB2Advis")

        # The chosen generator is similar to the original "BFI" and
        # uses all syntactically relevant indexes.
        # 选择的生成器类似于原始的 "BFI"，并使用所有语法相关的索引。
        candidates = candidates_per_query(
            workload,
            self.parameters["max_index_width"],
            candidate_generator=syntactically_relevant_indexes,
        )
        
        # Get utilized indexes and detailed query costs.
        # 获取利用的索引和详细的查询成本。
        utilized_indexes, query_details = get_utilized_indexes(
            workload, candidates, self.cost_evaluation, True
        )

        # Calculate the benefit of each index.
        # 计算每个索引的收益。
        index_benefits = self._calculate_index_benefits(utilized_indexes, query_details)
        
        # Merge indexes that are subsumed by others with higher benefit ratios.
        # 合并被其他具有更高收益率的索引包含的索引。
        index_benefits_subsumed = self._combine_subsumed(index_benefits)
        
        # Greedy selection based on benefit/size ratio (implicit in list order).
        # 基于收益/大小比率的贪婪选择（隐含在列表顺序中）。
        selected_index_benefits = []
        disk_usage = 0
        for index_benefit in index_benefits_subsumed:
            if disk_usage + index_benefit.size() <= self.disk_constraint:
                selected_index_benefits.append(index_benefit)
                disk_usage += index_benefit.size()

        # Try to improve the solution by swapping indexes (Variations).
        # 尝试通过交换索引来改进解决方案（变体）。
        if self.try_variations_seconds > 0:
            selected_index_benefits = self._try_variations(
                selected_index_benefits, index_benefits_subsumed, workload
            )
        return [index_benefit.index for index_benefit in selected_index_benefits]

    def _calculate_index_benefits(self, candidates, query_results):
        """
        Calculates the benefit of each candidate index.
        Benefit = Cost(without index) - Cost(with index).
        计算每个候选索引的收益。
        收益 = 成本（无索引） - 成本（有索引）。
        """
        indexes_benefit = []

        for index_candidate in candidates:
            benefit = 0

            for query, value in query_results.items():
                if index_candidate not in value["utilized_indexes"]:
                    continue
                # TODO adjust when having weights for queries
                benefit += value["cost_without_indexes"] - value["cost_with_indexes"]

            indexes_benefit.append(IndexBenefit(index_candidate, benefit))

        return sorted(indexes_benefit, reverse=True)

    # From the paper: "Combine any index subsumed
    # by an index with a higher ratio with that index."
    # The input must be a sorted list of IndexBenefit objects.
    # E.g., the output of _calculate_index_benefits()
    # 根据论文：“将任何被比率较高的索引包含的索引与该索引合并。”
    # 输入必须是 IndexBenefit 对象的排序列表。
    # 例如，_calculate_index_benefits() 的输出
    def _combine_subsumed(self, index_benefits):
        """
        Combines subsumed indexes. If index A is subsumed by index B and B has a better benefit/size ratio,
        A's benefit is added to B, and A is removed.
        合并被包含的索引。如果索引 A 被索引 B 包含，并且 B 具有更好的收益/大小比率，
        则将 A 的收益添加到 B，并移除 A。
        """
        # There is no point in subsuming with less than two elements
        # 如果少于两个元素，则没有必要进行包含合并
        if len(index_benefits) < 2:
            return index_benefits

        assert index_benefits == sorted(
            index_benefits,
            reverse=True,
            key=lambda index_benefit: index_benefit.benefit_size_ratio(),
        ), "the input of _combine_subsumed must be sorted"

        index_benefits_to_remove = set()
        for high_ratio_pos, index_benefit_high_ratio in enumerate(index_benefits):
            if index_benefit_high_ratio in index_benefits_to_remove:
                continue
            # Test all following elements (with lower ratios) in the list
            # 测试列表中的所有后续元素（比率较低）
            iteration_pos = high_ratio_pos + 1
            for index_benefit_lower_ratio in index_benefits[iteration_pos:]:
                if index_benefit_lower_ratio in index_benefits_to_remove:
                    continue
                if index_benefit_high_ratio.index.subsumes(
                    index_benefit_lower_ratio.index
                ):
                    index_benefit_high_ratio.benefit += index_benefit_lower_ratio.benefit
                    index_benefits_to_remove.add(index_benefit_lower_ratio)

        result_set = set(index_benefits) - index_benefits_to_remove
        # Sorting of a set results in a list
        # 对集合进行排序会产生一个列表
        return sorted(result_set, reverse=True)

    def _try_variations(self, selected_index_benefits, index_benefits, workload):
        """
        Tries to improve the current selection by randomly swapping selected indexes with unused ones.
        尝试通过将选定的索引与未使用的索引随机交换来改进当前选择。
        """
        logging.debug(f"Try variation for {self.try_variations_seconds} seconds")
        start_time = time.time()

        not_used_index_benefits = set(index_benefits) - set(selected_index_benefits)

        min_length = min(len(selected_index_benefits), len(not_used_index_benefits))
        if self.try_variations_max_removals > min_length:
            self.try_variations_max_removals = min_length

        if self.try_variations_max_removals == 0:
            return selected_index_benefits

        current_cost = self._evaluate_workload(selected_index_benefits, workload)
        logging.debug(f"Initial cost \t{current_cost}")
        selected_index_benefits_set = set(selected_index_benefits)

        while start_time + self.try_variations_seconds > time.time():
            number_of_exchanges = (
                random.randrange(1, self.try_variations_max_removals)
                if self.try_variations_max_removals > 1
                else 1
            )
            # Select random indexes to remove from current selection.
            # 从当前选择中选择要移除的随机索引。
            indexes_to_remove = frozenset(
                random.sample(list(selected_index_benefits_set), k=number_of_exchanges)
            )

            new_variaton = set(selected_index_benefits_set - indexes_to_remove)
            new_variation_size = sum(
                [index_benefit.size() for index_benefit in new_variaton]
            )

            # Select random indexes to add from unused set.
            # 从未使用集合中选择要添加的随机索引。
            indexes_to_add = random.sample(
                list(not_used_index_benefits), k=number_of_exchanges
            )
            assert len(indexes_to_add) == len(
                indexes_to_remove
            ), "_try_variations must remove the same number of indexes that are added."
            
            # Add new indexes if they fit in the budget.
            # 如果新索引适合预算，则添加它们。
            for index_benefit in indexes_to_add:
                if index_benefit.size() + new_variation_size > self.disk_constraint:
                    continue
                new_variaton.add(index_benefit)
                new_variation_size += index_benefit.size()

            # Evaluate the new configuration.
            # 评估新配置。
            cost_of_variation = self._evaluate_workload(new_variaton, workload)

            if cost_of_variation < current_cost:
                logging.debug(f"Lower cost found \t{current_cost}")
                current_cost = cost_of_variation
                selected_index_benefits_set = new_variaton

        return selected_index_benefits_set

    def _evaluate_workload(self, index_benefits, workload):
        """
        Evaluates the workload cost for a given set of index benefits.
        评估给定索引收益集合的工作负载成本。
        """
        index_candidates = [index_benefit.index for index_benefit in index_benefits]
        return self.cost_evaluation.calculate_cost(workload, index_candidates)


class IndexBenefit:
    """
    Helper class to store an index and its calculated benefit.
    Sortable by benefit-to-size ratio.
    用于存储索引及其计算收益的辅助类。
    可按收益大小比排序。
    """
    def __init__(self, index, benefit):
        self.index = index
        self.benefit = benefit

    def __eq__(self, other):
        if not isinstance(other, IndexBenefit):
            return False

        return other.index == self.index and self.benefit == other.benefit

    def __lt__(self, other):
        self_ratio = self.benefit_size_ratio()
        other_ratio = other.benefit_size_ratio()

        # For reproducible results, we also compare the index objects if the ratios
        # are equal
        # 为了获得可重现的结果，如果比率相等，我们也比较索引对象
        if self_ratio == other_ratio:
            return self.index < other.index

        return self_ratio < other_ratio

    def __hash__(self):
        return hash((self.index, self.benefit))

    def __repr__(self):
        return f"IndexBenefit({self.index}, {self.benefit})"

    def size(self):
        return self.index.estimated_size

    def benefit_size_ratio(self):
        return self.benefit / self.size()
