"""Local account store, scoped bearer sessions and audit trail."""
import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from config import DATA_DIR

DB = DATA_DIR / "auth.sqlite3"
ROLES = {"Administrator", "Editor", "Reviewer", "Viewer"}

@contextmanager
def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
        db.commit()
    finally:
        db.close()

def init():
    with connect() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL,role TEXT NOT NULL,disabled INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS grants(user_id INTEGER NOT NULL,knowledge_base TEXT NOT NULL,role TEXT NOT NULL,PRIMARY KEY(user_id,knowledge_base));
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER NOT NULL,expires_at TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,user_id INTEGER,action TEXT NOT NULL,knowledge_base TEXT,detail TEXT,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS service_keys(key_hash TEXT PRIMARY KEY,name TEXT NOT NULL,knowledge_base TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS login_attempts(id INTEGER PRIMARY KEY,username TEXT NOT NULL,created_at TEXT NOT NULL);
        """)

def timestamp(hours=0):
    return (datetime.now(timezone.utc)+timedelta(hours=hours)).isoformat()

def hash_password(password):
    if len(password)<12: raise ValueError("Password must have at least 12 characters")
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,310000)
    return 'pbkdf2_sha256$310000$'+salt.hex()+'$'+digest.hex()

def verify(password,stored):
    try:
        _,iterations,salt,digest=stored.split('$')
        candidate=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(iterations))
        return hmac.compare_digest(candidate,bytes.fromhex(digest))
    except (ValueError,TypeError): return False

def audit(user_id,action,kb=None,detail=None):
    with connect() as db:
        db.execute('INSERT INTO audit(user_id,action,knowledge_base,detail,created_at) VALUES(?,?,?,?,?)',(user_id,action,kb,detail,timestamp()))

def bootstrap(username,password,*,migrate_legacy=True):
    init()
    with connect() as db:
        if db.execute('SELECT 1 FROM users LIMIT 1').fetchone(): raise ValueError('Administrator already initialized')
        row=db.execute('INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)',(username,hash_password(password),'Administrator',timestamp()))
        user_id=row.lastrowid
    audit(user_id,'bootstrap')
    if migrate_legacy:
        from core import conversations
        conversations.init()
        with conversations.connect() as history:
            history.execute(
                'UPDATE sessions SET owner_user_id=? '
                'WHERE owner_user_id IS NULL',
                (user_id,),
            )
    return user_id

def create_user(username,password,role):
    if role not in ROLES or not username or len(username)>80: raise ValueError('Invalid user')
    with connect() as db:
        row=db.execute('INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)',(username,hash_password(password),role,timestamp()))
        return row.lastrowid

def login(username,password):
    init()
    with connect() as db:
        recent=db.execute("SELECT COUNT(*) FROM login_attempts WHERE username=? AND created_at >= ?",(username,timestamp(-.25))).fetchone()[0]
        if recent>=5: raise ValueError('Too many login attempts; try later')
        user=db.execute('SELECT * FROM users WHERE username=? AND disabled=0',(username,)).fetchone()
        if not user or not verify(password,user['password_hash']):
            db.execute('INSERT INTO login_attempts(username,created_at) VALUES(?,?)',(username,timestamp()))
            db.commit()
            raise ValueError('Invalid credentials')
        db.execute('DELETE FROM login_attempts WHERE username=?',(username,))
        token=secrets.token_urlsafe(48)
        db.execute('INSERT INTO sessions(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user['id'],timestamp(12),timestamp()))
        result={'access_token':token,'token_type':'bearer','expires_in':43200,'user':{'id':user['id'],'username':user['username'],'role':user['role']}}
    audit(user['id'],'login')
    return result

def identity(token):
    if not token: raise ValueError('Authentication required')
    with connect() as db:
        if token.startswith('ukp_'):
            service=db.execute('SELECT name,knowledge_base FROM service_keys WHERE key_hash=? AND revoked=0',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            if not service: raise ValueError('Invalid service credential')
            return {'id':None,'username':service['name'],'role':'Service','knowledge_base':service['knowledge_base']}
        row=db.execute('SELECT u.id,u.username,u.role,u.disabled,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.revoked=0',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not row or row['disabled'] or datetime.fromisoformat(row['expires_at'])<=datetime.now(timezone.utc): raise ValueError('Session expired')
        return dict(row)

def revoke(token):
    with connect() as db:
        db.execute('UPDATE sessions SET revoked=1 WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),))

def change_password(user_id,old,new):
    with connect() as db:
        row=db.execute('SELECT password_hash FROM users WHERE id=?',(user_id,)).fetchone()
        if not row or not verify(old,row[0]): raise ValueError('Invalid password')
        db.execute('UPDATE users SET password_hash=? WHERE id=?',(hash_password(new),user_id))
        db.execute('UPDATE sessions SET revoked=1 WHERE user_id=?',(user_id,))
    audit(user_id,'password_changed')

def grant(user_id,kb,role):
    if role not in ROLES: raise ValueError('Invalid role')
    with connect() as db:
        if not db.execute('SELECT 1 FROM users WHERE id=?',(user_id,)).fetchone(): raise ValueError('User not found')
        db.execute('INSERT INTO grants(user_id,knowledge_base,role) VALUES(?,?,?) ON CONFLICT(user_id,knowledge_base) DO UPDATE SET role=excluded.role',(user_id,kb,role))
    audit(user_id,'grant',kb,role)

def service_key(name,kb):
    token='ukp_'+secrets.token_urlsafe(48)
    with connect() as db:
        db.execute('INSERT INTO service_keys(key_hash,name,knowledge_base,created_at) VALUES(?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),name,kb,timestamp()))
    return token

def revoke_service_key(key_hash):
    with connect() as db:
        cursor=db.execute('UPDATE service_keys SET revoked=1 WHERE key_hash=?',(key_hash,))
        if not cursor.rowcount: raise ValueError('Service credential not found')

def service_keys():
    with connect() as db:
        return [dict(x) for x in db.execute('SELECT key_hash,name,knowledge_base,revoked,created_at FROM service_keys ORDER BY created_at DESC')]

def list_bases(user):
    with connect() as db:
        if user['role']=='Administrator':
            from knowledge_api import list_knowledge_bases
            return list_knowledge_bases()['knowledge_bases']
        if user['role']=='Service': return [user['knowledge_base']]
        return [x[0] for x in db.execute('SELECT knowledge_base FROM grants WHERE user_id=?',(user['id'],))]

def permitted(user,kb,required='Viewer'):
    if user['role']=='Service': return required=='Viewer' and user['knowledge_base']==kb
    if user['role']=='Administrator': return True
    with connect() as db:
        row=db.execute('SELECT role FROM grants WHERE user_id=? AND knowledge_base=?',(user['id'],kb)).fetchone()
    if not row: return False
    return required=='Viewer' or (user['role']==required and row['role'] in {required,'Administrator'})

if __name__=='__main__':
    import argparse,getpass
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['init-admin','issue-service']);parser.add_argument('--username',default='admin');parser.add_argument('--knowledge-base',default='default')
    args=parser.parse_args()
    if args.command=='init-admin':
        first=getpass.getpass('New administrator password: ');second=getpass.getpass('Confirm password: ')
        if first!=second: raise SystemExit('Passwords differ')
        bootstrap(args.username,first)
        print('Administrator initialized')
    else:
        password=getpass.getpass('Administrator password: ')
        with connect() as db:
            user=db.execute("SELECT * FROM users WHERE username=? AND role='Administrator' AND disabled=0",(args.username,)).fetchone()
        if not user or not verify(password,user['password_hash']): raise SystemExit('Invalid administrator credentials')
        from knowledge_api import get_directory
        get_directory(args.knowledge_base)
        print(service_key('mcp',args.knowledge_base))
