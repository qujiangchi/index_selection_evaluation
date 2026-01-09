import logging

from selection.index import Index
from selection.selection_algorithm import SelectionAlgorithm

DEFAULT_PARAMETERS = {"example_parameter": 3}


class ExampleAlgorithm(SelectionAlgorithm):
    """
    Example Algorithm.
    
    This is a simple example algorithm that blindly selects the first N columns as single-column indexes.
    It serves as a template for implementing new algorithms.

    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Get Indexable Columns];
        B --> C[Select First N Columns];
        C --> D[Create Single-Column Indexes];
        D --> E[Return Indexes];
        E --> F[End];
    ```
    """
    def __init__(self, database_connector, parameters):
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        self.example_parameter = self.parameters["example_parameter"]

    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using the Example algorithm.
        使用 Example 算法计算最佳索引。
        """
        logging.info("Start example index selection algorithm")
        columns = workload.indexable_columns()
        indexes = []
        # Simply select the first 'example_parameter' columns as single-column indexes
        # 简单地选择前 'example_parameter' 列作为单列索引
        for i in range(self.example_parameter):
            indexes.append(Index(columns[i]))
        return indexes
