import logging
import os
import subprocess

from selection.index import Index
from selection.selection_algorithm import SelectionAlgorithm

# Parameter is passed to dexter command line tool.
# 参数传递给 dexter 命令行工具。
# min_saving_percentage: The mimimum percentage that an index candidate must reduce the
#                        cost of a query to be selected
# min_saving_percentage: 索引候选必须降低查询成本的最小百分比才能被选中
DEFAULT_PARAMETERS = {"min_saving_percentage": 5}


# This algorithm implementation serves as an adapter for the Dexter index selection tool
# developed by Andrew Kane. The adapter calls the pre-installed tool.
# An introductory blog post can be found at:
# https://medium.com/@ankane/introducing-dexter-the-automatic-indexer-for-postgres-5f8fa8b28f27
# and the source code is published at: https://github.com/ankane/dexter/
# 该算法实现作为 Andrew Kane 开发的 Dexter 索引选择工具的适配器。
# 适配器调用预安装的工具。
# 介绍性博客文章可以在以下网址找到：
# https://medium.com/@ankane/introducing-dexter-the-automatic-indexer-for-postgres-5f8fa8b28f27
# 源代码发布在：https://github.com/ankane/dexter/
class DexterAlgorithm(SelectionAlgorithm):
    """
    Dexter Algorithm Adapter.
    
    This class serves as a wrapper for the external 'Dexter' tool. It executes Dexter 
    for each query in the workload and collects the recommended indexes.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Iterate over Workload Queries];
        B --> C[Prepare Query and Create Views];
        C --> D[Execute Dexter CLI Command];
        D --> E[Parse Dexter Output];
        E --> F[Extract Index Columns];
        F --> G[Cleanup Query and Drop Views];
        G --> H{More Queries?};
        H -- Yes --> B;
        H -- No --> I[Return Collected Indexes];
        I --> J[End];
    ```
    """
    def __init__(self, database_connector, parameters):
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Dexter tool.
        使用 Dexter 工具计算最佳索引。
        """
        min_percentage = self.parameters["min_saving_percentage"]
        database_name = self.database_connector.db_name

        index_columns = []

        for query in workload.queries:
            command = (
                f"dexter {database_name}"
                f' --min-cost-savings-pct {min_percentage} -s " '
            )
            # Prepare and cleaup query to create and drop view
            # (e.g. TPC-H query 15)
            # Commit because dexter tool creates another database connection
            # 准备和清理查询以创建和删除视图
            # （例如 TPC-H 查询 15）
            # 提交，因为 dexter 工具创建了另一个数据库连接
            command += self.database_connector._prepare_query(query)
            command += '"'
            self.database_connector.commit()
            p = subprocess.Popen(
                command,
                cwd=os.getcwd(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=True,
            )
            with p.stdout:
                output_string = p.stdout.read().decode("utf-8")
            p.wait()
            self.database_connector._cleanup_query(query)
            self.database_connector.commit()

            log_output = output_string.replace("\n", "")
            logging.debug(f"{query}: {log_output}")

            if "public." in output_string:
                index = output_string.split("public.")[1].split(" (")
                table_name = index[0]
                column_names = index[1].split(")")[0].split(", ")
                columns = []
                for column_name in column_names:
                    column_object = next(
                        (
                            c
                            for c in query.columns
                            if c.name == column_name and c.table.name == table_name
                        ),
                        None,
                    )
                    columns.append(column_object)
                # Check if the same index columns already in list
                # 检查列表中是否已存在相同的索引列
                if columns not in index_columns:
                    index_columns.append(columns)
        return [Index(c) for c in index_columns]
