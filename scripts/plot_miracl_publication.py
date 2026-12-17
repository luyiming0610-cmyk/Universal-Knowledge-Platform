#!/usr/bin/env python3
"""Render three publication figures from measured MIRACL metrics only (Pillow)."""
from pathlib import Path
import argparse
import json
import math
import os
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
MODES=['vector','bm25','hybrid_rrf','hybrid_rerank','query_aware_rule_routing']
LABELS=['Vector','BM25','Hybrid RRF','Hybrid + Rerank','Query-Aware']
C=['#1D4ED8','#0D9488','#B45309']; INK='#0F172A'; MUTED='#475569'; GRID='#CBD5E1'
NAMES=['17-miracl-retrieval-quality.png','18-miracl-retrieval-latency.png','19-miracl-quality-latency-tradeoff.png']

def font(size,bold=False):
    for candidate in [Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'/('arialbd.ttf' if bold else 'arial.ttf'),'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf']:
        try:return ImageFont.truetype(str(candidate),size)
        except OSError:pass
    raise RuntimeError('Arial or DejaVu Sans required')

def canvas(title,subtitle,footer,height=930):
    im=Image.new('RGB',(1600,height),'#F8FAFC'); d=ImageDraw.Draw(im)
    d.rectangle((0,0,1600,12),fill=C[0]); d.text((56,40),title,font=font(42,True),fill=INK)
    d.text((58,104),subtitle,font=font(23),fill=MUTED)
    d.line((56,height-76,1544,height-76),fill=GRID,width=2);d.text((58,height-51),footer,font=font(19),fill=MUTED)
    return im,d

def legend(d,labels):
    for j,name in enumerate(labels):
        x=320+j*355;d.rectangle((x,162,x+24,186),fill=C[j]);d.text((x+36,160),name,font=font(23,True),fill=INK)

def bars(metrics,out,latency=False):
    if latency:
        title='Retrieval latency | CPU, warm cache'; subtitle='240 queries per mode | end-to-end retrieve() | log scale'; keys=['mean','p50','p95']; labels=['Mean','P50','P95']; ticks=[100,1000,10000,100000]
        get=lambda m,k:metrics['latency_ms'][m][k]; pos=lambda v:320+(math.log10(v)-2)/3*1070; fmt=lambda v:f'{v:,.0f} ms'
    else:
        title='Retrieval quality | MIRACL-zh'; subtitle='240 queries | 55,129 passages | five strategies on the same closed pool';keys=['nDCG@10','MRR@10','Recall@100'];labels=keys;ticks=[0,.25,.5,.75,1];get=lambda m,k:metrics['splits']['all']['metrics'][k]['per_mode'][m]['mean'];pos=lambda v:320+1070*v;fmt=lambda v:f'{v:.4f}'
    im,d=canvas(title,subtitle,'Source: v1.2.0-miracl-zh-p104r2/metrics.json | Not an official full-corpus MIRACL score.')
    legend(d,labels)
    for tick in ticks:
        x=pos(tick);d.line((x,215,x,775),fill=GRID,width=2);d.text((x,794),fmt(tick),font=font(19),fill=MUTED,anchor='mt')
    for i,(m,label) in enumerate(zip(MODES,LABELS)):
        y=235+i*108;d.text((56,y+34),label,font=font(25,True),fill=INK,anchor='lm')
        for j,k in enumerate(keys):
            v=get(m,k);yy=y+j*28;end=pos(v)
            d.rectangle((320,yy,end,yy+20),fill=C[j]);d.text((end+10,yy+10),fmt(v),font=font(19,True),fill=INK,anchor='lm')
    im.save(out/NAMES[int(latency)],optimize=True)

def tradeoff(metrics,out):
    im,d=canvas('Quality vs. latency | engineering trade-off','nDCG@10 vs. mean end-to-end latency | log x-axis | higher and further left is better','Source: same 240-query closed-pool run | CPU warm cache | No stage-level timing is inferred.',820)
    x0,x1,y0,y1=160,1430,650,195
    x=lambda v:x0+(math.log10(v)-2)/3*(x1-x0);y=lambda v:y0-(v-.2)/.65*(y0-y1)
    for tick in [100,1000,10000,100000]:
        xx=x(tick);d.line((xx,y1,xx,y0),fill=GRID,width=2);d.text((xx,y0+18),f'{tick:,} ms',font=font(21),fill=MUTED,anchor='mt')
    for tick in [.2,.3,.4,.5,.6,.7,.8]:
        yy=y(tick);d.line((x0,yy,x1,yy),fill=GRID,width=2);d.text((x0-15,yy),f'{tick:.1f}',font=font(21),fill=MUTED,anchor='rm')
    offsets=[(20,-22),(-22,24),(-24,-45),(-20,-28),(-24,31)]
    for i,(m,label) in enumerate(zip(MODES,LABELS)):
        v=metrics['splits']['all']['metrics']['nDCG@10']['per_mode'][m]['mean'];t=metrics['latency_ms'][m]['mean'];xx,yy=x(t),y(v);dx,dy=offsets[i];color=C[0] if i==0 else C[1] if i==3 else C[2]
        d.ellipse((xx-9,yy-9,xx+9,yy+9),fill=color,outline='white',width=2);d.line((xx,yy,xx+dx,yy+dy),fill=color,width=2)
        d.text((xx+dx,yy+dy),f'{label}  {v:.4f}',font=font(22,True),fill=INK,anchor='lm' if dx>0 else 'rm')
    im.save(out/NAMES[2],optimize=True)

def generate(metrics_file,out):
    out.mkdir(parents=True,exist_ok=True);metrics=json.loads(metrics_file.read_text(encoding='utf-8'));bars(metrics,out);bars(metrics,out,True);tradeoff(metrics,out)
    print('3 data-driven figures generated')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--out',type=Path);a=p.parse_args();generate(a.root/'benchmarks/results/v1.2.0-miracl-zh-p104r2/metrics.json',a.out or a.root/'docs/screenshots')

if __name__=='__main__':main()
