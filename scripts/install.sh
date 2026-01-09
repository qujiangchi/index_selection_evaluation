#!/bin/bash

function reados()
{
    string=$(uname -rv)
    if [[ $string == *"Ubuntu"* || $string == *"Debian"* ]]; then
        echo 'debian'
    elif [[ $string == *"Darwin"* ]]; then
        echo 'darwin'
    fi
}

# Update git submodules
# 更新 git 子模块
git submodule update --init --recursive

if [[ $(reados) == 'debian' ]]; then
    # Install Python 3 and pip
    # 安装 Python 3 和 pip
    sudo apt install python3 python3-pip

    # Install PostgreSQL 14
    # 安装 PostgreSQL 14
    wget --quiet -O - https://www.postgresql.org/media/keys/ACCC4CF8.asc | sudo apt-key add -
    echo "deb http://apt.postgresql.org/pub/repos/apt/ `lsb_release -cs`-pgdg main" |sudo tee  /etc/apt/sources.list.d/pgdg.list
    sudo apt update
    sudo apt -y install postgresql-14 postgresql-client-14 postgresql-server-dev-14

    # Create PostgreSQL user
    # 创建 PostgreSQL 用户
    sudo -u postgres createuser -s $(whoami);
    eval "sudo -u postgres psql -c 'alter user \"$(whoami)\" with superuser;'"

    # Install Dexter
    # 安装 Dexter
    # https://github.com/ankane/dexter/blob/master/guides/Linux.md
    wget -qO- https://dl.packager.io/srv/pghero/dexter/key | sudo apt-key add -
    sudo wget -O /etc/apt/sources.list.d/dexter.list \
      https://dl.packager.io/srv/pghero/dexter/master/installer/ubuntu/18.04.repo
    sudo apt update
    sudo apt -y install dexter

    # Install dependencies for TPC-DS kit
    # 安装 TPC-DS kit 的依赖项
    # https://github.com/gregrahn/tpcds-kit
    sudo apt -y install flex bison byacc
elif [[ $(reados) == 'darwin' ]]; then
    # Install dependencies on macOS
    # 在 macOS 上安装依赖项
    brew install python3

    brew install postgresql@14
    brew services start postgresql
    brew install ankane/brew/dexter
fi

# Build and install HypoPG
# 编译并安装 HypoPG
cd hypopg
make
sudo make install
rm *.bc import/*.bc
cd ..

# Install Python requirements
# 安装 Python 依赖项
pip3 install -r requirements.txt
