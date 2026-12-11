import re
import hashlib
import os
import shutil
import tempfile
import json
import io
from urllib.parse import urlsplit
from core.web_import import fetch_page

from pathlib import Path
from threading import RLock

from fastapi import (
    APIRouter,
    HTTPException,
    UploadFile,
    File,
    Query,
    Depends,
    Request,
)
from core.local_access import require_local

from pydantic import BaseModel

from config import (
    BASE_DIR,
    DATA_DIR,
    DOCUMENTS_DIR,
    settings,
)

from core.document_loader import (
    load_documents,
    is_metadata_sidecar,
    SYSTEM_METADATA_FIELDS,
)
from core.text_splitter import split_documents
from core.vector_store import (
    get_vector_store,
    sync_documents,
)
from core.rules import load_rules, save_rules, path_for
from core.vector_store import collection_name_for
from config import VECTOR_DB_DIR


router = APIRouter(
    prefix="/knowledge-bases",
    tags=["Knowledge Management"],
)

KNOWLEDGE_ROOT = DATA_DIR / "knowledge_bases"
KNOWLEDGE_ROOT.mkdir(parents=True, exist_ok=True)

MAX_FILE_SIZE = 20 * 1024 * 1024

LOCK = RLock()


class KnowledgeBaseRequest(BaseModel):
    name: str

class RulesRequest(BaseModel):
    rules: dict

class WebImportRequest(BaseModel):
    url: str
    overwrite: bool = False

class MetadataUpdate(BaseModel):
    metadata: dict

@router.get('/{name}/documents/preview')
def preview_document(name:str,source:str,local_guard=Depends(require_local)):
    directory=get_directory(name)
    files={p.relative_to(directory).as_posix():p for p in get_files(directory)}
    path=files.get(source)
    if not path: raise HTTPException(404,'Document not found')
    from core.document_loader import load_documents
    documents=[d for d in load_documents(directory,name) if d.metadata.get('source')==source]
    return {'source':source,'preview':'\n\n'.join(d.page_content for d in documents)[:20000],
            'metadata':documents[0].metadata if documents else {}}

@router.put('/{name}/documents/metadata')
def update_document_metadata(name:str,source:str,data:MetadataUpdate,local_guard=Depends(require_local)):
    directory=get_directory(name)
    files={p.relative_to(directory).as_posix():p for p in get_files(directory)}
    path=files.get(source)
    if not path: raise HTTPException(404,'Document not found')
    allowed = (
        set(load_rules(name)['metadata_fields'])
        | {'category', 'tags', 'source_url'}
    ) - SYSTEM_METADATA_FIELDS
    if set(data.metadata)-allowed or any(not isinstance(v,(str,int,float,bool)) for v in data.metadata.values()):
        raise HTTPException(400,'Invalid metadata')
    sidecar = path.with_name(
        path.name + '.metadata.json'
    )

    with LOCK:

        if sidecar.is_symlink():
            raise HTTPException(
                400,
                'Metadata symbolic links are forbidden',
            )

        previous = (
            sidecar.read_bytes()
            if sidecar.exists()
            else None
        )
        try:
            sidecar.write_text(json.dumps(data.metadata,ensure_ascii=False),encoding='utf-8')
            result=sync_knowledge_base(name)
            return {'status':'updated','index':result}
        except Exception:
            if previous is None: sidecar.unlink(missing_ok=True)
            else: sidecar.write_bytes(previous)
            raise

@router.post("/{name}/web")
def import_web_page(name: str, request: WebImportRequest, local_guard=Depends(require_local)):
    get_directory(name)
    try:
        content = fetch_page(request.url)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    digest = hashlib.sha256(request.url.encode("utf-8")).hexdigest()[:16]
    filename = f"web_{digest}.html"
    upload = UploadFile(file=io.BytesIO(content), filename=filename)
    result = upload_document(name, upload, overwrite=request.overwrite,
                             metadata_json=json.dumps({"source_url": request.url}))
    return {**result, "url": request.url}

@router.get("/{name}/rules")
def get_rules(name: str, local_guard=Depends(require_local)):
    get_directory(name)
    return load_rules(name)

@router.put("/{name}/rules")
def update_rules(name: str, request: RulesRequest, local_guard=Depends(require_local)):
    get_directory(name)
    try:
        return save_rules(name, request.rules)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

@router.delete("/{name}")
def delete_knowledge_base(name: str, confirm: str = Query(...), local_guard=Depends(require_local)):
    if name == settings.knowledge_base:
        raise HTTPException(400, "Default knowledge base cannot be deleted")
    if confirm != name:
        raise HTTPException(400, "Confirmation must equal knowledge base name")
    with LOCK:
        directory = get_directory(name)
        import chromadb
        client = chromadb.PersistentClient(path=str(VECTOR_DB_DIR))
        try:
            client.delete_collection(collection_name_for(name))
        except chromadb.errors.NotFoundError:
            pass
        shutil.rmtree(directory)
        get_vector_store.cache_clear()
        from core.keyword_index import invalidate
        invalidate(name)
        path_for(name).unlink(missing_ok=True)
    return {"status": "success", "knowledge_base": name}


def validate_name(name: str):

    if not re.fullmatch(
        r"[a-z0-9][a-z0-9_-]{0,63}",
        name,
    ):
        raise HTTPException(
            status_code=400,
            detail="知识库名称只能使用小写字母、数字、下划线和连字符",
        )

    if Path(name).is_reserved():
        raise HTTPException(
            status_code=400,
            detail="知识库名称不合法",
        )


def get_directory(name: str):

    validate_name(name)

    if name == settings.knowledge_base:
        directory = DOCUMENTS_DIR
    else:
        directory = KNOWLEDGE_ROOT / name

    if directory.is_symlink():
        raise HTTPException(
            status_code=400,
            detail="不支持符号链接目录",
        )

    if not directory.is_dir():
        raise HTTPException(
            status_code=404,
            detail="知识库不存在",
        )

    return directory


def get_files(directory: Path):

    return [
        path
        for path in sorted(directory.rglob("*"))
        if path.is_file()
        and not path.is_symlink()
        and not is_metadata_sidecar(path)
        and path.resolve().is_relative_to(
            directory.resolve()
        )
        and path.suffix.lower()
        in settings.supported_extensions
    ]


# 获取知识库列表
@router.get("")
def list_knowledge_bases(request: Request = None):

    with LOCK:

        names = {
            settings.knowledge_base
        }

        for path in KNOWLEDGE_ROOT.iterdir():

            if (
                path.is_dir()
                and not path.is_symlink()
                and path.name != "_rules"
                and re.fullmatch(
                    r"[a-z0-9][a-z0-9_-]{0,63}",
                    path.name,
                )
            ):
                names.add(path.name)

        if request is not None and getattr(request.state,'identity',None):
            from core.auth import permitted
            names={name for name in names if permitted(request.state.identity,name)}
        return {"knowledge_bases":sorted(names)}


# 创建知识库
@router.post("")
def create_knowledge_base(
    request: KnowledgeBaseRequest,
    local_guard=Depends(require_local),
):

    name = request.name.strip()

    validate_name(name)

    with LOCK:

        directory = KNOWLEDGE_ROOT / name

        if (
            name == settings.knowledge_base
            or directory.exists()
        ):
            raise HTTPException(
                status_code=409,
                detail="知识库已经存在",
            )

        directory.mkdir()

    return {
        "status": "success",
        "knowledge_base": name,
    }


# 获取文档列表
@router.get("/{name}/documents")
def list_documents(name: str, local_guard=Depends(require_local)):

    directory = get_directory(name)

    with LOCK:

        db = get_vector_store(name)

        records = db.get(
            include=["metadatas"]
        )

        indexed_hashes = {}

        for metadata in (
            records.get("metadatas") or []
        ):

            if not metadata:
                continue

            source = metadata.get("source")

            indexed_hashes.setdefault(
                source, set()
            ).add(
                metadata.get("content_hash")
            )

        files = []

        for path in get_files(directory):

            source = path.relative_to(
                directory
            ).as_posix()

            content_hash = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()

            indexed = (
                indexed_hashes.get(source)
                == {content_hash}
            )

            files.append({
                "source": source,
                "filename": path.name,
                "size_bytes": path.stat().st_size,
                "file_type": path.suffix.lower(),
                "indexed": indexed,
            })

        return {
            "knowledge_base": name,
            "document_count": len(files),
            "chunk_count": len(records["ids"]),
            "documents": files,
        }


# 上传文档
@router.post("/{name}/documents")
def upload_document(
    name: str,
    file: UploadFile = File(...),
    overwrite: bool = Query(False),
    metadata_json: str = Query("{}"),
    local_guard=Depends(require_local),
):

    directory = get_directory(name)

    filename = file.filename or ""

    if (
        not filename
        or filename in {".", ".."}
        or any(
            char in filename
            for char in '/\\:*?"<>|'
        )
        or filename.endswith((" ", "."))
        or Path(filename).is_reserved()
        or any(ord(c) < 32 for c in filename)
    ):
        raise HTTPException(
            status_code=400,
            detail="文件名称不合法",
        )

    if is_metadata_sidecar(filename):
        raise HTTPException(
            status_code=400,
            detail="内部元数据文件不能作为文档上传",
        )

    extension = Path(filename).suffix.lower()

    if extension not in settings.supported_extensions:

        raise HTTPException(
            status_code=400,
            detail="不支持该文件类型",
        )

    content = file.file.read(
        MAX_FILE_SIZE + 1
    )

    if len(content) > MAX_FILE_SIZE:

        raise HTTPException(
            status_code=413,
            detail="文件不能超过20MB",
        )

    if not content:

        raise HTTPException(
            status_code=400,
            detail="文件不能为空",
        )

    if extension in {".txt", ".md"}:

        try:
            content.decode("utf-8-sig")

        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="文本文件必须采用UTF-8编码",
            )

    if (
        extension == ".pdf"
        and not content.startswith(b"%PDF-")
    ):
        raise HTTPException(
            status_code=400,
            detail="PDF文件格式不正确",
        )

    target = directory / filename

    try:
        custom = json.loads(metadata_json)
        allowed = (
            set(load_rules(name)["metadata_fields"])
            | {"category", "tags", "source_url"}
        ) - SYSTEM_METADATA_FIELDS
        if not isinstance(custom, dict) or set(custom) - allowed or any(
            not isinstance(v, (str, int, float, bool)) for v in custom.values()
        ):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid document metadata")

    with LOCK:

        meta_target = directory / (
            filename + '.metadata.json'
        )

        temporary_target = target.with_name(
            target.name + '.uploading'
        )

        if any(
            item.is_symlink()
            for item in (
                target,
                meta_target,
                temporary_target,
            )
        ):
            raise HTTPException(
                400,
                'Symbolic links are forbidden',
            )

        if target.exists() and not overwrite:
            raise HTTPException(409, "Document already exists")
        previous = target.read_bytes() if target.exists() else None
        meta_path = directory / (filename + ".metadata.json")
        previous_meta = meta_path.read_bytes() if meta_path.exists() else None
        tmp = target.with_name(target.name + ".uploading")
        try:
            tmp.write_bytes(content)
            os.replace(tmp, target)
            meta_path.write_text(json.dumps(custom, ensure_ascii=False), encoding="utf-8")
            sync_knowledge_base(name)
        except Exception:
            tmp.unlink(missing_ok=True)
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(previous)
            if previous_meta is None:
                meta_path.unlink(missing_ok=True)
            else:
                meta_path.write_bytes(previous_meta)
            try:
                sync_knowledge_base(name)
            except Exception:
                pass
            raise

    return {
        "status": "uploaded",
        "filename": filename,
        "indexed": True,
    }


# 更新知识库索引
@router.post("/{name}/sync")
def sync_knowledge_base(name: str, local_guard=Depends(require_local)):

    directory = get_directory(name)

    with LOCK:

        if any(
            path.is_symlink()
            for path in directory.rglob("*")
        ):
            raise HTTPException(
                status_code=400,
                detail="知识库目录中存在符号链接",
            )

        try:

            documents = load_documents(
                directory=directory,
                knowledge_base=name,
            )

            chunks = split_documents(
                documents
            )

        except Exception:

            raise HTTPException(
                status_code=422,
                detail="文档解析失败，请检查文件",
            )

        if not chunks:

            raise HTTPException(
                status_code=400,
                detail="没有可索引的有效文档",
            )

        previous = get_vector_store(name).get(include=["metadatas"])
        old_hashes = {}
        for metadata in previous.get("metadatas") or []:
            if metadata:
                old_hashes.setdefault(metadata.get("source"), set()).add(metadata.get("content_hash"))
        new_hashes = {}
        for chunk in chunks:
            new_hashes.setdefault(chunk.metadata.get("source"), set()).add(chunk.metadata.get("content_hash"))
        changed_sources = [source for source, hashes in old_hashes.items() if new_hashes.get(source) != hashes]
        result = sync_documents(
            chunks,
            knowledge_base=name,
        )
        if changed_sources:
            from contextlib import closing
            from core.wiki_engine import connect
            from core.wiki_sync import invalidate_knowledge
            from core.knowledge_graph import invalidate_source
            with closing(connect()) as wiki_db:
                for source in changed_sources:
                    invalidate_knowledge(wiki_db, name, source)
                wiki_db.commit()
            for source in changed_sources:
                invalidate_source(name, source)

    return {
        "status": "success",
        **result,
    }


# 删除文档及其向量
@router.delete("/{name}/documents")
def delete_document(
    name: str,
    source: str = Query(...),
    local_guard=Depends(require_local),
):

    directory = get_directory(name)

    with LOCK:

        files = {
            path.relative_to(
                directory
            ).as_posix(): path
            for path in get_files(directory)
        }

        target = files.get(source)

        if target is None:

            raise HTTPException(
                status_code=404,
                detail="文档不存在",
            )

        db = get_vector_store(name)

        records = db.get(
            where={
                "source": {"$eq": source}
            },
            include=[],
        )

        ids = records["ids"]

        backup = target.read_bytes()
        meta_path = target.with_name(target.name + ".metadata.json")
        meta_backup = meta_path.read_bytes() if meta_path.exists() else None
        target.unlink()
        meta_path.unlink(missing_ok=True)
        try:
            if ids:
                db.delete(ids=ids)
                from core.keyword_index import invalidate
                invalidate(name)
            from contextlib import closing
            from core.wiki_engine import connect
            from core.wiki_sync import invalidate_knowledge
            from core.knowledge_graph import invalidate_source
            with closing(connect()) as wiki_db:
                invalidate_knowledge(wiki_db, name, source)
                wiki_db.commit()
            invalidate_source(name, source, "source_deleted")
        except Exception:
            target.write_bytes(backup)
            if meta_backup is not None:
                meta_path.write_bytes(meta_backup)
            raise

    return {
        "status": "success",
        "source": source,
        "removed_chunks": len(ids),
    }
