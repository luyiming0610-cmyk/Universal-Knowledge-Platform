"""Human-reviewed feedback and deduplicated knowledge gaps."""
import json
from contextlib import closing
from core.wiki_engine import connect, now
from core.wiki_governance import normalize

STATES={"pending","reviewing","accepted","rejected"}
KINDS={"answer_feedback","correction","gap","supplement","merge","strategy"}

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS knowledge_feedback(id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,kind TEXT NOT NULL,question TEXT NOT NULL,question_key TEXT NOT NULL,content TEXT NOT NULL,evidence_source TEXT,evidence_text TEXT,claim_id INTEGER,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL,updated_at TEXT NOT NULL,UNIQUE(knowledge_base,kind,question_key,content));
    CREATE TABLE IF NOT EXISTS feedback_reviews(id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,feedback_id INTEGER NOT NULL,old_status TEXT NOT NULL,new_status TEXT NOT NULL,reviewer TEXT NOT NULL,reason TEXT NOT NULL,before_json TEXT NOT NULL,after_json TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS curated_knowledge(id INTEGER PRIMARY KEY,knowledge_base TEXT NOT NULL,feedback_id INTEGER NOT NULL,version INTEGER NOT NULL,content TEXT NOT NULL,evidence_source TEXT NOT NULL,evidence_text TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(knowledge_base,feedback_id,version));
    """)

def submit(kb,kind,question,content="",source=None,evidence=None,claim_id=None):
    if kind not in KINDS or not question.strip():
        raise ValueError("Invalid feedback")
    key=normalize(question)
    with closing(connect()) as db:
        init(db)
        row=db.execute("SELECT * FROM knowledge_feedback WHERE knowledge_base=? AND kind=? AND question_key=? AND content=?",(kb,kind,key,content)).fetchone()
        if row:
            return dict(row)
        db.execute("INSERT INTO knowledge_feedback(knowledge_base,kind,question,question_key,content,evidence_source,evidence_text,claim_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(kb,kind,question,key,content,source,evidence,claim_id,now(),now()))
        db.commit()
        return dict(db.execute("SELECT * FROM knowledge_feedback WHERE id=last_insert_rowid()").fetchone())

def list_feedback(kb,status=None):
    with closing(connect()) as db:
        init(db)
        sql="SELECT * FROM knowledge_feedback WHERE knowledge_base=?"; args=[kb]
        if status:
            if status not in STATES: raise ValueError("Invalid status")
            sql+=" AND status=?"; args.append(status)
        return [dict(x) for x in db.execute(sql+" ORDER BY id DESC",args)]

def review(kb,item_id,status,reviewer,reason):
    if status not in STATES-{"pending"} or not reviewer.strip() or not reason.strip():
        raise ValueError("Invalid review")
    from core.profiles import current
    if len(reason.strip())<current(kb).get('review_rules',{}).get('min_reason_length',1):
        raise ValueError('Review reason too short')
    with closing(connect()) as db:
        init(db)
        row=db.execute("SELECT * FROM knowledge_feedback WHERE knowledge_base=? AND id=?",(kb,item_id)).fetchone()
        if not row or row['status'] in {"accepted","rejected"}:
            raise ValueError("Feedback unavailable")
        before=dict(row)
        if status=="accepted" and row['kind'] in {"correction","supplement","merge"}:
            if not row['evidence_source'] or not row['evidence_text']:
                raise ValueError("Original evidence required")
            from core.wiki_engine import read_source
            chunks=read_source(kb,row['evidence_source'])
            if not any(row['evidence_text'] in chunk['content'] for chunk in chunks):
                raise ValueError("Evidence not found in original source")
            version=db.execute('SELECT COALESCE(MAX(version),0)+1 FROM curated_knowledge WHERE knowledge_base=? AND feedback_id=?',(kb,item_id)).fetchone()[0]
            db.execute("UPDATE curated_knowledge SET status='historical' WHERE knowledge_base=? AND feedback_id=? AND status='pending_revalidation'",(kb,item_id))
            db.execute("INSERT INTO curated_knowledge(knowledge_base,feedback_id,version,content,evidence_source,evidence_text,status,created_at) VALUES(?,?,?,?,?,?,'approved',?)",(kb,item_id,version,row['content'],row['evidence_source'],row['evidence_text'],now()))
        db.execute("UPDATE knowledge_feedback SET status=?,updated_at=? WHERE id=?",(status,now(),item_id))
        after=dict(db.execute("SELECT * FROM knowledge_feedback WHERE id=?",(item_id,)).fetchone())
        db.execute("INSERT INTO feedback_reviews(knowledge_base,feedback_id,old_status,new_status,reviewer,reason,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(kb,item_id,row['status'],status,reviewer,reason,json.dumps(before),json.dumps(after),now()))
        db.commit()
        return after

def reopen_invalidated(kb,item_id,reviewer,reason):
    with closing(connect()) as db:
        init(db)
        row=db.execute("SELECT * FROM knowledge_feedback WHERE knowledge_base=? AND id=? AND status='accepted'",(kb,item_id)).fetchone()
        stale=db.execute("SELECT 1 FROM curated_knowledge WHERE knowledge_base=? AND feedback_id=? AND status='pending_revalidation'",(kb,item_id)).fetchone()
        if not row or not stale: raise ValueError('No invalidated accepted feedback')
        before=dict(row)
        db.execute("UPDATE knowledge_feedback SET status='reviewing',updated_at=? WHERE id=?",(now(),item_id))
        after=dict(db.execute('SELECT * FROM knowledge_feedback WHERE id=?',(item_id,)).fetchone())
        db.execute("INSERT INTO feedback_reviews(knowledge_base,feedback_id,old_status,new_status,reviewer,reason,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(kb,item_id,'accepted','reviewing',reviewer,reason,json.dumps(before),json.dumps(after),now()))
        db.commit()
        return after

def history(kb,item_id):
    with closing(connect()) as db:
        init(db)
        return [dict(x) for x in db.execute('SELECT * FROM feedback_reviews WHERE knowledge_base=? AND feedback_id=? ORDER BY id',(kb,item_id))]

def suggest_strategy(kb):
    with closing(connect()) as db:
        init(db)
        events=db.execute("SELECT trace_json FROM adaptive_events WHERE knowledge_base=? ORDER BY id DESC LIMIT 100",(kb,)).fetchall() if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='adaptive_events'").fetchone() else []
        gaps=db.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE knowledge_base=? AND kind='gap' AND status='pending'",(kb,)).fetchone()[0]
    traces=[json.loads(x[0]) for x in events]
    fallbacks=sum(bool(x.get('fallback')) for x in traces)
    if not traces or not fallbacks:
        return {'suggestion':None,'observations':{'queries':len(traces),'fallbacks':fallbacks,'open_gaps':gaps}}
    from core.profiles import current
    configured=current(kb)['retrieval']['candidate_count']
    text=json.dumps({'observations':{'queries':len(traces),'fallbacks':fallbacks,'open_gaps':gaps},'proposed_retrieval':{'candidate_count':min(100,configured+5)}},ensure_ascii=False)
    item=submit(kb,'strategy','Adaptive retrieval fallback',text)
    return {'suggestion':item,'observations':{'queries':len(traces),'fallbacks':fallbacks,'open_gaps':gaps}}

def apply_strategy(kb,item_id):
    with closing(connect()) as db:
        init(db)
        item=db.execute("SELECT * FROM knowledge_feedback WHERE knowledge_base=? AND id=? AND kind='strategy' AND status='accepted'",(kb,item_id)).fetchone()
        if not item: raise ValueError('Accepted strategy suggestion not found')
        proposal=json.loads(item['content'])['proposed_retrieval']
    from core.profiles import current,apply
    profile=current(kb)
    profile['retrieval'].update(proposal)
    return apply(kb,profile)
