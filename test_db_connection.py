import psycopg2
import os

db_name = "indexselection_tpch___0_001"
user = "root"  # 根据之前的 whoami 结果

try:
    print(f"Trying to connect to {db_name} as user {user}...")
    conn = psycopg2.connect(f"dbname={db_name} user={user}")
    print("Connection successful!")
    cur = conn.cursor()
    cur.execute("SELECT version();")
    print(f"Database version: {cur.fetchone()[0]}")
    conn.close()
except Exception as e:
    print(f"Connection failed: {e}")
