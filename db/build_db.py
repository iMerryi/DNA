# -*- coding: utf-8 -*-
import os, sqlite3

DB_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT   = os.path.dirname(DB_DIR)
DB     = os.path.join(ROOT, "data", "db", "medical_archive.db")

os.makedirs(os.path.dirname(DB), exist_ok=True)
conn = sqlite3.connect(DB)
conn.execute("PRAGMA foreign_keys = ON")
for name in ["04_建表脚本_v4.0.sql", "v4.1_S2_种子_sections_fields.sql"]:
    with open(os.path.join(DB_DIR, name), encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    print("已执行：", name)

q = lambda s: conn.execute(s).fetchone()[0]
print("表数", q("select count(*) from sqlite_master where type='table' and name not like 'sqlite_%'"), "应10")
print("索引", q("select count(*) from sqlite_master where type='index' and (name like 'idx_%' or name like 'uq_%')"), "应21")
print("表头", q("select count(*) from sections"), "应8")
print("空  ", q("select count(*) from fields"), "应16")
print("库文件：", DB)
conn.close()
