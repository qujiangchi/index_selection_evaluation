#!/bin/bash

# Start the postgresql service and pin it to the NUMA node of the current process
# (e.g. after creating a process on a specific NUMA node `numactl -N2 -m2 zsh`)
# 启动 postgresql 服务并将其固定到当前进程的 NUMA 节点
# （例如，在特定 NUMA 节点上创建进程后 `numactl -N2 -m2 zsh`）

sudo service postgresql start

# Get CPU IDs for the current NUMA node
# 获取当前 NUMA 节点的 CPU ID
numacpu_ids=$(numactl --show | sed -n -e 's/^.*physcpubind: //p' | awk '{$1=$1};1' | sed -e "s/ /,/g")

# Get the PID of the postgres postmaster process
# 获取 postgres postmaster 进程的 PID
postmaster_pid=$(pidof postgres | xargs -n1 | sort | head -n1)

# Pin the postmaster process to the CPUs
# 将 postmaster 进程固定到 CPU
sudo taskset -pc $numacpu_ids $postmaster_pid

# Pin all other postgres processes to the CPUs
# 将所有其他 postgres 进程固定到 CPU
pidof postgres -o $postmaster_pid | sudo xargs -n1 taskset -pc $numacpu_ids
