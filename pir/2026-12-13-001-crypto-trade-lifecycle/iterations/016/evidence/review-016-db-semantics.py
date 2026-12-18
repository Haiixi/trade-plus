import os, sys, datetime, psycopg
sys.path.insert(0, '/tmp/r16-review/repo/runtime/python')
from tradepulse_runtime.strategy_runner import db
DSN = os.environ['PG_DSN']
class InTx:
    def __init__(self, conn): self.conn = conn
    def cursor(self): return self.conn.cursor()
    def commit(self): pass
UTC = datetime.timezone.utc
T1 = datetime.datetime(2026, 12, 19, 0, 0, tzinfo=UTC)
T0 = T1 - datetime.timedelta(minutes=5)
T2 = T1 + datetime.timedelta(minutes=5)
inst = 'BINANCE:SPOT:PIRR16REVIEW'
conn = psycopg.connect(DSN)
try:
    with conn.cursor() as cur:
        cur.execute("select id from strategies order by id limit 1")
        sid = cur.fetchone()[0]
        cur.execute("delete from strategy_evaluations where strategy_id=%s and instrument_id=%s and interval=%s", (sid, inst, '5m'))
    wrap = InTx(conn)
    def snap(label):
        with conn.cursor() as cur:
            cur.execute("select last_bar_open_time, last_result from strategy_evaluations where strategy_id=%s and instrument_id=%s and interval=%s", (sid, inst, '5m'))
            row = cur.fetchone(); print(label, row); return row
    db.record_strategy_evaluation(wrap, sid, inst, '5m', T1, 'SUCCESS')
    assert snap('first T1 SUCCESS:') == (T1, 'SUCCESS')
    db.record_strategy_evaluation(wrap, sid, inst, '5m', T1, 'ERROR')
    assert snap('same-bar replay T1 ERROR:') == (T1, 'ERROR')
    db.record_strategy_evaluation(wrap, sid, inst, '5m', T0, 'SUCCESS')
    assert snap('older T0 SUCCESS must keep T1 ERROR:') == (T1, 'ERROR')
    db.record_strategy_evaluation(wrap, sid, inst, '5m', T2, 'SUCCESS')
    assert snap('newer T2 SUCCESS:') == (T2, 'SUCCESS')
    db.record_strategy_evaluation(wrap, sid, inst, '5m', T1, 'ERROR')
    assert snap('older T1 ERROR must keep T2 SUCCESS:') == (T2, 'SUCCESS')
    try:
        db.record_strategy_evaluation(wrap, sid, inst, '5m', T2, 'WHATEVER')
    except ValueError as e:
        print('invalid rejected:', e)
    else:
        raise AssertionError('invalid result not rejected')
    assert snap('after invalid still T2 SUCCESS:') == (T2, 'SUCCESS')
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("select count(*) from strategy_evaluations where strategy_id=%s and instrument_id=%s and interval=%s", (sid, inst, '5m'))
        assert cur.fetchone()[0] == 0
    print('DB_SEMANTICS: PASS; rollback clean; sentinel absent')
finally:
    try: conn.rollback()
    except Exception: pass
    conn.close()