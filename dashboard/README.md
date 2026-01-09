# Algorithm Evaluation Dashboard

## Overview
This is a professional visualization dashboard for algorithm evaluation results, specifically designed for index selection algorithms.

## Features
1. **Visualization Components**:
   - Interactive ECharts (Bar, Line, Scatter).
   - Multi-dimensional data display (Runtime, Cost, Memory).
2. **Comparison Analysis**:
   - Multi-algorithm parallel comparison.
   - Significance analysis (T-test) for performance differences.
3. **Performance Monitoring**:
   - Key Performance Indicators (KPIs).
   - Resource consumption monitoring (Memory).

## Tech Stack
- **Backend**: Python FastAPI
- **Frontend**: Vue.js 3, ECharts 5, Tailwind CSS
- **Data Processing**: Pandas, SciPy

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r dashboard/requirements.txt
   ```

2. Run the server:
   ```bash
   python3 -m uvicorn dashboard.app:app --host 0.0.0.0 --port 8000 --reload
   ```

3. Open the dashboard:
   Open the browser at the provided URL (e.g., http://localhost:8000).

## Usage
1. **Select File**: Choose a result CSV file from the top dropdown.
2. **Filter Algorithms**: Use the checkboxes to select algorithms to visualize.
3. **Explore Tabs**:
   - **Overview**: High-level metrics and charts.
   - **Query Analysis**: Detailed per-query performance.
   - **Comparison**: Statistical significance tests between two algorithms.
