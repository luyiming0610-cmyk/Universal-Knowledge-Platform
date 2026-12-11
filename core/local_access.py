from fastapi import HTTPException, Request

def require_local(request: Request):
    host=request.headers.get('host','').split(':')[0].lower()
    client=request.client.host if request.client else ''
    if host not in {'127.0.0.1','localhost','testserver'} or client not in {'127.0.0.1','::1','testclient'}:
        raise HTTPException(403,'Local management only')
