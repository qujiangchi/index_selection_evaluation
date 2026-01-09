# Replace '|\n' with '\n' in all .dat files using Perl
# 使用 Perl 在所有 .dat 文件中将 '|\n' 替换为 '\n'
perl -i -pe 's/\|\n/\n/g' *.dat
