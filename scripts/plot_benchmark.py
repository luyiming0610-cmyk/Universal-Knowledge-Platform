"""Render publication figures from the archived metrics, using Pillow (already a UI dependency).
Run from any directory: python scripts/plot_benchmark.py
No model inference or application runtime writes.
"""
import argparse
import json
import math
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FINAL = '7d1dbcb967a4ea584b3059e3ad6e15a347a2c2f9'
LOCAL = '654533bdd264dbd906c46337b2d15a260c037503'
MODES = ('vector', 'bm25', 'hybrid', 'hybrid_rerank', 'query_aware')
LABELS = ('Vector', 'BM25', 'Hybrid RRF', 'Hybrid + Rerank', 'Query-Aware')
COLORS = ('#385C86', '#208276', '#B26832')
INK, SECONDARY, GRID = '#182C43', '#4D6276', '#DDE5EE'


def load(root):
    p = root / 'benchmarks/results'
    read = lambda f: json.loads(f.read_text(encoding='utf-8'))
    ci, qa = p / 'v1.1.0-linux-ci', p / 'p0-c-local'
    cm, qm = read(ci / 'manifest.json'), read(qa / 'manifest.json')
    assert cm['git_commit'] == FINAL and cm['status'] == 'complete' and not cm['qa_enabled']
    assert not cm['git_dirty'] and cm['device'] == 'cpu' and cm['documents'] == 20
    assert qm['git_commit'] == LOCAL and qm['status'] == 'complete' and qm['qa_enabled'] and qm['qa_split'] == 'holdout'
    assert cm['dataset_manifest_sha256'] == qm['dataset_manifest_sha256']
    c, q = read(ci / 'metrics.json'), read(qa / 'metrics.json')
    for mode in MODES:
        a = c['all'][mode]
        b = q['holdout'][mode]['qa']
        assert a['case_count'] == 80 and a['answerable_count'] == 67 and a['qa'] is None
        assert b['qa_cases'] == 28 and b['answerable_cases'] == 24 and b['unanswerable_cases'] == 4
        assert b['semantic_correctness'] == 'not_measured'
        assert all(0 <= a['metrics']['5'][k]['mean'] <= 1 for k in ('recall','full_evidence','mrr'))
        assert math.isfinite(a['latency_ms']['p95']) and a['latency_ms']['p95'] > 0
        assert 0 <= b['correct_refusal_rate'] <= 1 and 0 <= b['false_refusal_rate'] <= 1
    return c, q


def font(size, bold=False):
    win = Path(os.getenv('WINDIR', 'C:/Windows')) / 'Fonts' / ('arialbd.ttf' if bold else 'arial.ttf')
    for path in [str(win), 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf']:
        try: return ImageFont.truetype(path, size)
        except OSError: pass
    raise RuntimeError('Arial or DejaVu Sans is required to render legible charts')


def canvas(title, subtitle, foot, height=820):
    im = Image.new('RGB', (1600, height), '#F8FAFC')
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 1600, 12), fill=COLORS[0])
    d.text((56, 39), title, font=font(43, True), fill=INK)
    d.text((58, 103), subtitle, font=font(23), fill=SECONDARY)
    d.line((56,height-78,1544,height-78),fill=GRID,width=2)
    d.text((58,height-55),foot,font=font(19),fill=SECONDARY)
    return im,d


def axis(d, left, right, top, bottom, ticks, pos, fmt):
    for tick in ticks:
        x=pos(tick)
        d.line((x,top,x,bottom),fill=GRID,width=2)
        d.text((x,bottom+12),fmt(tick),font=font(20),fill=SECONDARY,anchor='mt')


def quality(c, out):
    im,d=canvas('Retrieval quality at K = 5','80 questions | 67 answerable | 20 synthetic documents | locked Linux CPU run',
                'Source: v1.1.0-linux-ci/metrics.json | Commit 7d1dbcb | No external generalization claim.', 890)
    x0,x1=305,1410
    pos=lambda n:x0+(x1-x0)*n
    axis(d,x0,x1,220,754,[0,.25,.5,.75,1],pos,lambda n:f'{n:.0%}')
    names=('Recall@5','Full evidence@5','MRR@5')
    for j,name in enumerate(names):
        x=305+j*390; d.rounded_rectangle((x,161,x+25,186),radius=4,fill=COLORS[j]);d.text((x+37,159),name,font=font(23,True),fill=INK)
    for i,(mode,label) in enumerate(zip(MODES,LABELS)):
        y=235+i*105
        d.text((56,y+38),label,font=font(25,True),fill=INK,anchor='lm')
        for j,k in enumerate(('recall','full_evidence','mrr')):
            v=c['all'][mode]['metrics']['5'][k]['mean']; yy=y+j*28
            d.rounded_rectangle((x0,yy,pos(v),yy+20),radius=4,fill=COLORS[j])
            d.text((pos(v)+10,yy+10),f'{v:.4f}' if k=='mrr' else f'{v:.2%}',font=font(20,True),fill=INK,anchor='lm')
    im.save(out/'14-retrieval-quality.png',optimize=True)


def latency(c,out):
    im,d=canvas('Retrieval latency: the CPU trade-off','P95 across 80 queries | warm process and model | excludes indexing and generation',
                'Source: v1.1.0-linux-ci/metrics.json | Commit 7d1dbcb | Latency is machine-specific.',720)
    vals=[c['all'][m]['latency_ms']['p95'] for m in MODES]
    x0,x1=325,1390
    high=max(2000,10**math.ceil(math.log10(max(vals))))
    pos=lambda v:x0+(x1-x0)*math.log10(v)/math.log10(high)
    ticks=[10**i for i in range(int(math.log10(high))+1)]
    axis(d,x0,x1,195,580,ticks,pos,lambda v:f'{v:,} ms')
    d.text((x0,153),'Log scale (equal distances represent equal ratios)',font=font(22,True),fill=SECONDARY)
    for i,(label,v) in enumerate(zip(LABELS,vals)):
        y=238+69*i; color=COLORS[2] if i==3 else COLORS[0]
        d.text((56,y),label,font=font(25,True),fill=INK,anchor='lm')
        d.line((x0,y,pos(v),y),fill=color,width=5)
        d.ellipse((pos(v)-10,y-10,pos(v)+10,y+10),fill=color)
        d.text((pos(v)+18,y),f'{v:,.2f} ms',font=font(22,True),fill=INK,anchor='lm')
    im.save(out/'15-retrieval-latency.png',optimize=True)


def refusal(q,out):
    im,d=canvas('Refusal remains a reliability gap','Historical Windows QA run | 28 holdout cases per mode | only 4 unanswerable cases',
                'Source: p0-c-local/metrics.json | Commit 654533b | Application statuses, not factual accuracy.',720)
    x0,x1=325,1390
    pos=lambda v:x0+(x1-x0)*v
    axis(d,x0,x1,195,580,[0,.25,.5,.75,1],pos,lambda v:f'{int(v*4)}/4')
    d.text((x0,153),'Correct refusals among the 4 unanswerable questions',font=font(22,True),fill=SECONDARY)
    for i,(mode,label) in enumerate(zip(MODES,LABELS)):
        b=q['holdout'][mode]['qa']; v=b['correct_refusal_rate']; n=round(v*b['unanswerable_cases']); y=238+69*i
        d.text((56,y),label,font=font(25,True),fill=INK,anchor='lm')
        if v: d.rounded_rectangle((x0,y-14,pos(v),y+14),radius=5,fill=COLORS[1])
        else: d.ellipse((x0-7,y-7,x0+7,y+7),fill=COLORS[2])
        d.text((pos(v)+15,y),f'{n}/4 ({v:.0%})',font=font(23,True),fill=INK,anchor='lm')
    im.save(out/'16-refusal-evaluation.png',optimize=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--out',type=Path)
    a=p.parse_args();c,q=load(a.root);out=a.out or a.root/'docs/screenshots';out.mkdir(parents=True,exist_ok=True)
    quality(c,out);latency(c,out);refusal(q,out)
    print('3 data-driven figures generated:',out)

if __name__=='__main__': main()
