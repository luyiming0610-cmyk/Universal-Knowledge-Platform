from fastapi import APIRouter, HTTPException, Request, Depends
from core.local_access import require_local
from pydantic import BaseModel, Field
from core import auth

router=APIRouter(prefix='/auth',tags=['Authentication'],dependencies=[Depends(require_local)])

class Login(BaseModel):
    username:str
    password:str
class ChangePassword(BaseModel):
    old_password:str
    new_password:str=Field(min_length=12)
class CreateUser(BaseModel):
    username:str
    password:str=Field(min_length=12)
    role:str
class Grant(BaseModel):
    user_id:int
    knowledge_base:str
    role:str
class ServiceKey(BaseModel):
    name:str
    knowledge_base:str

def current(request):
    user=getattr(request.state,'identity',None)
    if user is None: raise HTTPException(401,'Authentication required')
    return user

def admin(request):
    user=current(request)
    if user['role']!='Administrator': raise HTTPException(403,'Administrator required')
    return user

@router.post('/login')
def login(data:Login):
    try: return auth.login(data.username,data.password)
    except ValueError as exc: raise HTTPException(401,str(exc)) from exc

@router.get('/me')
def me(request:Request):
    user=current(request)
    return {'id':user['id'],'username':user['username'],'role':user['role'],'knowledge_bases':auth.list_bases(user)}

@router.post('/logout')
def logout(request:Request):
    user=current(request)
    auth.revoke(request.headers['authorization'].split(' ',1)[1])
    auth.audit(user['id'],'logout')
    return {'status':'success'}

@router.post('/password')
def password(request:Request,data:ChangePassword):
    user=current(request)
    if user['role']=='Service': raise HTTPException(403,'Not a user session')
    try: auth.change_password(user['id'],data.old_password,data.new_password)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'status':'success'}

@router.post('/users')
def create_user(request:Request,data:CreateUser):
    user=admin(request)
    try: user_id=auth.create_user(data.username,data.password,data.role)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    auth.audit(user['id'],'user_created',detail=str(user_id))
    return {'user_id':user_id}

@router.post('/grants')
def grant(request:Request,data:Grant):
    user=admin(request)
    from knowledge_api import get_directory
    get_directory(data.knowledge_base)
    try: auth.grant(data.user_id,data.knowledge_base,data.role)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    auth.audit(user['id'],'grant_changed',data.knowledge_base,str(data.user_id))
    return {'status':'success'}

@router.post('/service-keys')
def service_key(request:Request,data:ServiceKey):
    user=admin(request)
    from knowledge_api import get_directory
    get_directory(data.knowledge_base)
    token=auth.service_key(data.name,data.knowledge_base)
    auth.audit(user['id'],'service_key_created',data.knowledge_base,data.name)
    return {'token':token,'knowledge_base':data.knowledge_base}

@router.get('/service-keys')
def list_service_keys(request:Request):
    admin(request)
    return {'keys':auth.service_keys()}

@router.delete('/service-keys/{key_hash}')
def revoke_service_key(request:Request,key_hash:str):
    user=admin(request)
    try: auth.revoke_service_key(key_hash)
    except ValueError as exc: raise HTTPException(404,str(exc)) from exc
    auth.audit(user['id'],'service_key_revoked',detail=key_hash[:12])
    return {'status':'revoked'}



class RegistrationInput(BaseModel):

    username: str = Field(
        min_length=3,
        max_length=64,
    )

    password: str = Field(
        min_length=12,
        max_length=128,
    )


def registration_enabled():

    import os

    return os.getenv(
        "UKP_REGISTRATION_MODE",
        "admin-only",
    ).strip().lower() == "open"


@router.get("/registration")
def registration_status():

    return {
        "enabled": registration_enabled()
    }


@router.post("/register", status_code=201)
def register(data: RegistrationInput):

    import re
    import sqlite3

    if not registration_enabled():

        raise HTTPException(
            403,
            "Registration is disabled",
        )

    username = data.username.strip()

    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{2,63}",
        username,
    ):

        raise HTTPException(
            400,
            "Invalid username",
        )

    auth.init()

    # 注册前必须已经由本地管理员完成初始化。
    # 自助注册不能创建管理员或获取知识库权限。

    with auth.connect() as db:

        db.execute("""
            CREATE TABLE IF NOT EXISTS registration_attempts (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL
            )
        """)

        db.commit()

        db.execute("BEGIN IMMEDIATE")

        administrator = db.execute("""
            SELECT id FROM users
            WHERE role = 'Administrator'
              AND disabled = 0
            LIMIT 1
        """).fetchone()

        if not administrator:

            raise HTTPException(
                503,
                "Administrator initialization required",
            )

        cutoff = auth.timestamp(-0.25)

        db.execute(
            "DELETE FROM registration_attempts "
            "WHERE created_at < ?",
            (cutoff,),
        )

        recent = db.execute(
            "SELECT COUNT(*) FROM registration_attempts"
        ).fetchone()[0]

        if recent >= 20:

            raise HTTPException(
                429,
                "Registration rate limit reached",
            )

        db.execute(
            "INSERT INTO registration_attempts "
            "(created_at) VALUES (?)",
            (auth.timestamp(),),
        )

    try:

        user_id = auth.create_user(
            username,
            data.password,
            "Viewer",
        )

    except sqlite3.IntegrityError:

        raise HTTPException(
            409,
            "Username is unavailable",
        )

    except ValueError:

        raise HTTPException(
            400,
            "Invalid registration",
        )

    auth.audit(
        user_id,
        "self_registration",
    )

    return {
        "status": "created",
        "role": "Viewer",
    }
