"""SQLite-backed customer data with CSV exchange."""
import csv, hashlib, os, shutil
from datetime import datetime
from . import settings
from .db import now_str
from .utils import fa_to_en_digits, sanitize_cell

COLUMNS = ["ردیف","کد فروشنده","کد مسیر","کد مشتری","نام","تلفن","آدرس"]

class ExcelError(Exception):
    pass

def sha256_of(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(65536),b""): h.update(chunk)
    return h.hexdigest()

class ExcelManager:
    def __init__(self, db, path=None):
        self.db=db
        self.path=path or getattr(settings,"CSV_PATH",os.path.join(settings.DATA_DIR,"customers.csv"))
        self.ensure_exists()
    def ensure_exists(self):
        if os.path.exists(self.path): return False
        os.makedirs(os.path.dirname(self.path),exist_ok=True)
        with open(self.path,"w",newline="",encoding="utf-8-sig") as f: csv.writer(f).writerow(COLUMNS)
        return True
    def _rows(self):
        return self.db.query("SELECT code,seller_code,route_code,name,phone,address FROM customers WHERE active=1 ORDER BY code")
    def _write_csv(self, rows):
        os.makedirs(os.path.dirname(self.path),exist_ok=True); tmp=self.path+".tmp"
        with open(tmp,"w",newline="",encoding="utf-8-sig") as f:
            w=csv.writer(f); w.writerow(COLUMNS)
            for i,r in enumerate(rows,1): w.writerow([i,r.get("seller_code",""),r.get("route_code",""),r.get("code",""),r.get("name",""),r.get("phone",""),r.get("address","")])
        os.replace(tmp,self.path)
    def file_status(self):
        e=os.path.exists(self.path)
        return {"path":self.path,"exists":e,"external_modified":self.check_external_change(),"size":os.path.getsize(self.path) if e else 0,"mtime":datetime.fromtimestamp(os.path.getmtime(self.path)).strftime("%Y-%m-%d %H:%M:%S") if e else "","rows":len(self._rows()),"last_sync":self.db.get_meta("data_last_sync","")}
    def validate_and_sync(self, actor="startup"):
        rows=[]
        if os.path.exists(self.path) and os.path.getsize(self.path)>0:
            with open(self.path,newline="",encoding="utf-8-sig") as f:
                rd=csv.reader(f); next(rd,None); seen=set()
                for line in rd:
                    if not line or not any(str(x).strip() for x in line): continue
                    v=list(line)+[""]*7; code=fa_to_en_digits(v[3]).strip()
                    if not code: raise ExcelError("ردیفی بدون کد مشتری در CSV یافت شد")
                    if code in seen: raise ExcelError("کد مشتری تکراری در CSV: "+code)
                    seen.add(code); rows.append((code,fa_to_en_digits(v[1]).strip(),fa_to_en_digits(v[2]).strip(),v[4].strip(),fa_to_en_digits(v[5]).strip(),v[6].strip()))
            with self.db.tx() as cur:
                cur.execute("DELETE FROM customers"); cur.executemany("INSERT INTO customers(code,seller_code,route_code,name,phone,address,revision,active) VALUES(?,?,?,?,?,?,1,1)",rows)
        else: self._write_csv(self._rows())
        self.db.set_meta("data_last_sync",now_str()); self.db.set_meta("data_sha",sha256_of(self.path)); return len(self._rows())
    def check_external_change(self):
        return bool(os.path.exists(self.path) and self.db.get_meta("data_sha") and self.db.get_meta("data_sha")!=sha256_of(self.path))
    def backup(self, reason="change"):
        self._write_csv(self._rows()); os.makedirs(settings.BACKUP_DIR,exist_ok=True)
        dest=os.path.join(settings.BACKUP_DIR,"customers_{}_{}.csv".format(datetime.now().strftime("%Y%m%d_%H%M%S"),reason)); shutil.copy2(self.path,dest); self._prune_backups(); return dest
    def _prune_backups(self):
        files=sorted(f for f in os.listdir(settings.BACKUP_DIR) if f.endswith(".csv"))
        for f in files[:-settings.MAX_BACKUPS]:
            try: os.unlink(os.path.join(settings.BACKUP_DIR,f))
            except OSError: pass
    def list_backups(self):
        out=[]
        try:
            for f in sorted(os.listdir(settings.BACKUP_DIR),reverse=True):
                if f.endswith(".csv"):
                    p=os.path.join(settings.BACKUP_DIR,f); out.append({"file":f,"size":os.path.getsize(p),"mtime":datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M:%S")})
        except OSError: pass
        return out
    def _sync_file(self):
        self._write_csv(self._rows()); self.db.set_meta("data_sha",sha256_of(self.path))
    def apply_edit(self, customer_code, field, new_value, actor):
        if field not in {"name","phone","address"}: raise ExcelError("فیلد نامعتبر")
        with self.db.tx() as cur:
            cur.execute("UPDATE customers SET "+field+"=?,revision=revision+1 WHERE code=?",(sanitize_cell(new_value),str(customer_code)))
            if cur.rowcount==0: raise ExcelError("کد مشتری پیدا نشد: "+str(customer_code))
        self._sync_file()
    def apply_add_customer(self,data,actor):
        try:
            with self.db.tx() as cur: cur.execute("INSERT INTO customers(code,seller_code,route_code,name,phone,address,revision,active) VALUES(?,?,?,?,?,?,1,1)",tuple(data.get(k,"") for k in ("code","seller_code","route_code","name","phone","address")))
        except Exception as exc: raise ExcelError("ثبت مشتری ناموفق بود: "+str(exc))
        self._sync_file()
    def apply_update_customer(self,customer_code,data,actor=None):
        fields=[k for k in ("seller_code","route_code","name","phone","address") if k in data]
        if fields:
            with self.db.tx() as cur: cur.execute("UPDATE customers SET "+",".join(f+"=?" for f in fields)+",revision=revision+1 WHERE code=?", [sanitize_cell(data[f]) for f in fields]+[str(customer_code)])
        self._sync_file()
    def apply_delete_customer(self,customer_code,actor=None):
        with self.db.tx() as cur: cur.execute("UPDATE customers SET active=0,revision=revision+1 WHERE code=?",(str(customer_code),))
        self._sync_file()
    def create_from_rows(self,rows):
        with self.db.tx() as cur:
            cur.execute("DELETE FROM customers"); cur.executemany("INSERT INTO customers(code,seller_code,route_code,name,phone,address,revision,active) VALUES(?,?,?,?,?,?,1,1)",[tuple(r.get(k,"") for k in ("code","seller_code","route_code","name","phone","address")) for r in rows])
        self._sync_file()
