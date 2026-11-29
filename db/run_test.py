import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from data_store_v41 import DataStore

ds = DataStore(os.path.join(ROOT, "data", "db", "medical_archive.db"))

s = ds.get_form_schema()
print("表头", len(s["sections"]), "空", len(s["fields"]), "选项", len(s["options"]))

rid = ds.create_record("测试儿童", "male")
print("建档", rid)
print("保存", ds.save_answers(rid, [{"field_key": "past_medical_history", "option_keys": []}]))
print("读取", ds.load_answers(rid))
print("载荷", ds.export_payload(rid))
