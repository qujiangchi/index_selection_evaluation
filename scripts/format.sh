echo "===== Sorting imports ====="
# Sort imports in 'selection/' directory
# 对 'selection/' 目录中的导入进行排序
isort --recursive --trailing-comma --line-width 90 --multi-line 3 selection/
# Sort imports in 'tests/' directory
# 对 'tests/' 目录中的导入进行排序
isort --recursive --trailing-comma --line-width 90 --multi-line 3 tests/

echo ""
echo "===== Formatting via black ====="

# Format code in 'selection/' directory using black
# 使用 black 格式化 'selection/' 目录中的代码
black --line-length 90 selection/
# Format code in 'tests/' directory using black
# 使用 black 格式化 'tests/' 目录中的代码
black --line-length 90 tests
