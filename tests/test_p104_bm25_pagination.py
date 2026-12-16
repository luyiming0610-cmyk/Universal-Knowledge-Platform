import pytest

from core import keyword_index as ki


class Collection:
    def __init__(self, n, threshold=None, fail_at=None, duplicate=False,
                 empty=False, misalign=False, changing=False):
        self.n=n; self.threshold=threshold; self.fail_at=fail_at
        self.duplicate=duplicate; self.empty=empty; self.misalign=misalign
        self.changing=changing; self.calls=[]; self.count_calls=0

    def count(self):
        self.count_calls+=1
        return self.n + (self.changing and self.count_calls>1)

    def get(self, *, limit, offset, include):
        self.calls.append((limit,offset,include))
        if self.fail_at==offset: raise ValueError('other failure')
        if self.threshold and limit>self.threshold: raise RuntimeError('too many SQL variables')
        if self.empty and offset: return {'ids':[],'documents':[],'metadatas':[]}
        ids=[str(i) for i in range(offset,min(offset+limit,self.n))]
        if self.duplicate and offset: ids[0]='0'
        docs=['doc '+i for i in ids]
        metas=[{'chunk_id':i} for i in ids]
        if self.misalign and offset: metas.pop()
        return {'ids':ids,'documents':docs,'metadatas':metas}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    ki.corpus.cache_clear()
    ki.LOAD_DIAGNOSTICS.clear()
    monkeypatch.setattr('core.retriever.tokens',lambda s:s.split())
    monkeypatch.setattr(ki,'BM25Okapi',lambda tokens: {'count':len(tokens)})
    yield
    ki.corpus.cache_clear()


def setup(monkeypatch,c):
    monkeypatch.setattr(ki,'client',lambda: type('Client',(),{'get_collection':lambda self,name:c})())
    return c


@pytest.mark.parametrize('n,pages,last',[(12,1,12),(256,1,256),(512,2,256),(600,3,88),(55129,216,89)])
def test_page_boundaries_and_alignment(monkeypatch,n,pages,last):
    c=setup(monkeypatch,Collection(n))
    docs,metas,index=ki.corpus('kb',0)
    assert len(docs)==len(metas)==index['count']==n
    assert all(d=='doc '+m['chunk_id'] for d,m in zip(docs,metas))
    assert len(c.calls)==pages and c.calls[-1][0]==last
    assert ki.LOAD_DIAGNOSTICS['kb']['pages']==pages
    assert ki.corpus('kb',0)[0] is docs  # generation cache preserved
    assert len(c.calls)==pages


@pytest.mark.parametrize('kwargs,error',[
    ({'duplicate':True},'Duplicate'),({'empty':True},'Incomplete'),
    ({'misalign':True},'Incomplete'),({'changing':True},'changed'),
])
def test_incomplete_pages_are_rejected(monkeypatch,kwargs,error):
    c=setup(monkeypatch,Collection(300,**kwargs))
    with pytest.raises(RuntimeError,match=error):ki.corpus('kb',0)
    assert 'kb' not in ki.LOAD_DIAGNOSTICS


def test_other_error_propagates_without_retry(monkeypatch):
    c=setup(monkeypatch,Collection(300,fail_at=256))
    with pytest.raises(ValueError,match='other failure'):ki.corpus('kb',0)
    assert [offset for _,offset,_ in c.calls]==[0,256]


@pytest.mark.parametrize('threshold,final_size,downgrades',[(128,128,1),(64,64,2),(32,32,3)])
def test_sql_limit_downgrade_keeps_offset_contiguous(monkeypatch,threshold,final_size,downgrades):
    c=setup(monkeypatch,Collection(551,threshold=threshold))
    docs,metas,_=ki.corpus('kb',0)
    assert len(docs)==len(metas)==551
    accepted=[(limit,offset) for limit,offset,_ in c.calls if limit<=threshold]
    assert [offset for _,offset in accepted]==list(range(0,551,final_size))
    assert ki.LOAD_DIAGNOSTICS['kb']['downgrades']==downgrades
    assert ki.LOAD_DIAGNOSTICS['kb']['page_size']==final_size


def test_page_request_preserves_original_parameters(monkeypatch):
    c=setup(monkeypatch,Collection(300))
    ki.corpus('kb',0)
    assert all(include==['documents','metadatas'] for _,_,include in c.calls)
    assert all(offset in (0,256) for _,offset,_ in c.calls)
