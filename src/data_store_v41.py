# -*- coding: utf-8 -*-
"""v4.1 数据层（契约 §8）：get_form_schema / save_answers / load_answers / export_payload"""
import sqlite3
import threading
from datetime import datetime


class DataStoreError(Exception):
    pass


class DataStore:
    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")

    def close(self):
        with self._lock:
            self._conn.close()

    # ---------- 接口 1：表单结构 ----------
    def get_form_schema(self, section_key=None):
        with self._lock:
            sections = [dict(r) for r in self._conn.execute(
                "SELECT id, section_key, name_cn, name_en, parent_id, level, sort_order "
                "FROM sections ORDER BY sort_order")]

            sql = ("SELECT f.id, f.field_key, f.name_cn, f.name_en, s.section_key, "
                   "f.value_type, f.is_multi, f.is_required, f.sort_order "
                   "FROM fields f JOIN sections s ON s.id = f.section_id ")
            params = []
            if section_key:
                sql += "WHERE s.section_key = ? "
                params.append(section_key)
            sql += "ORDER BY s.sort_order, f.sort_order"

            fields = []
            for r in self._conn.execute(sql, params):
                d = dict(r)
                d["label_cn"] = d.pop("name_cn")   # 契约对外叫 label_cn
                d["label_en"] = d.pop("name_en")
                fields.append(d)

            options = [dict(r) for r in self._conn.execute(
                "SELECT o.option_key, o.name_cn, o.name_en, o.source, o.icd_code, "
                "f.field_key, o.sort_order FROM options o "
                "JOIN fields f ON f.id = o.field_id WHERE o.is_active = 1 "
                "ORDER BY f.sort_order, o.sort_order")]

            return {"sections": sections, "fields": fields, "options": options}

    # ---------- 接口 2：存答案 ----------
    def save_answers(self, record_id, answers):
        if not isinstance(answers, list):
            raise DataStoreError("answers 必须是列表")

        with self._lock:
            cur = self._conn.cursor()
            if not cur.execute("SELECT 1 FROM archive_records WHERE record_id = ?",
                               (record_id,)).fetchone():
                raise DataStoreError("档案不存在：%s" % record_id)

            now = datetime.now().isoformat(timespec="seconds")
            saved = 0
            try:
                for item in answers:
                    field_key = item.get("field_key")
                    keys = list(dict.fromkeys(item.get("option_keys") or []))  # 去重

                    frow = cur.execute("SELECT id FROM fields WHERE field_key = ?",
                                       (field_key,)).fetchone()
                    if not frow:
                        raise DataStoreError("未知的空：%s" % field_key)
                    field_id = frow["id"]

                    # 先删后插：同一份档案同一空重复保存 = 覆盖，不会撞唯一索引
                    cur.execute("DELETE FROM answers WHERE record_id = ? AND field_id = ?",
                                (record_id, field_id))

                    for key in keys:
                        orow = cur.execute(
                            "SELECT id FROM options WHERE option_key = ? AND field_id = ?",
                            (key, field_id)).fetchone()
                        if not orow:
                            raise DataStoreError(
                                "选项不存在或不属于该空：%s / %s" % (field_key, key))
                        cur.execute(
                            "INSERT INTO answers (record_id, field_id, option_id, seq, updated_at)"
                            " VALUES (?, ?, ?, 0, ?)",
                            (record_id, field_id, orow["id"], now))
                        saved += 1
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            return {"saved": saved, "skipped": []}

    # ---------- 接口 3：读答案 ----------
    def load_answers(self, record_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT f.field_key, o.name_cn AS display, a.seq FROM answers a "
                "JOIN fields f ON f.id = a.field_id "
                "JOIN options o ON o.id = a.option_id "
                "WHERE a.record_id = ? ORDER BY f.sort_order, a.seq, a.id",
                (record_id,))
            return [dict(r) for r in rows]

    # ---------- 接口 4：导出给加密用 ----------
    def export_payload(self, record_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.section_key, f.field_key, o.option_key FROM answers a "
                "JOIN fields f ON f.id = a.field_id "
                "JOIN sections s ON s.id = f.section_id "
                "JOIN options o ON o.id = a.option_id "
                "WHERE a.record_id = ? "
                "ORDER BY s.sort_order, f.sort_order, a.seq, a.id", (record_id,))
            payload = {}
            for r in rows:
                payload.setdefault(r["section_key"] + "." + r["field_key"], []).append(
                    r["option_key"])
            return payload

    # ---------- 契约外，建档要用 ----------
    def create_record(self, name, gender=""):
        with self._lock:
            day = datetime.now().strftime("%Y%m%d")
            cur = self._conn.cursor()
            n = cur.execute("SELECT COUNT(*) FROM archive_records WHERE record_id LIKE ?",
                            ("ARCHIVE_%s_%%" % day,)).fetchone()[0] + 1
            rid = "ARCHIVE_%s_%03d" % (day, n)
            now = datetime.now().isoformat(timespec="seconds")
            cur.execute("INSERT INTO archive_records "
                        "(record_id, name, gender, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?)", (rid, name, gender, now, now))
            self._conn.commit()
            return rid


# ---------- 自测：直接 python src/data_store_v41.py ----------
if __name__=="__&#8203;main__":
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ds = DataStore(os.path.join(root, "data", "db", "medical_archive.db"))

    s = ds.get_form_schema()
    print("表头", len(s["sections"]), "空", len(s["fields"]), "选项", len(s["options"]))

    rid = ds.create_record("测试儿童", "male")
    print("建档", rid)
    print("保存", ds.save_answers(rid, [{"field_key": "past_medical_history", "option_keys": []}]))
    print("读取", ds.load_answers(rid))
    print("载荷", ds.export_payload(rid))
