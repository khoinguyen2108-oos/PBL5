import sqlite3, datetime, os, sys
sys.stdout.reconfigure(encoding='utf-8')

DB_PATH = os.path.join(os.path.dirname(__file__), "parking.db")
conn = sqlite3.connect(DB_PATH)
now = datetime.datetime.now().isoformat()

rows = conn.execute("SELECT plate, vehicle_type FROM vehicles WHERE status='inside'").fetchall()
print(f"Inside: {len(rows)}")
for r in rows:
    print(f"  {r[0]} ({r[1]})")

cur = conn.execute(
    "UPDATE vehicles SET exit_time=?, fee=0, duration_min=0, status='exited' WHERE status='inside'",
    (now,)
)
conn.commit()
print(f"Cleared: {cur.rowcount}")

still = conn.execute("SELECT COUNT(*) FROM vehicles WHERE status='inside'").fetchone()[0]
print(f"Remaining inside: {still}")
conn.close()
