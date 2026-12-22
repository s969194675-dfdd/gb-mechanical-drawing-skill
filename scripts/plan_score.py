"""Private evaluator. The evidence-based repair process never reads the key."""
import json


def unique(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):raise ValueError('duplicate JSON key')
    return obj


def parse(text):
    return json.loads(text,object_pairs_hook=unique,parse_constant=lambda s:(_ for _ in ()).throw(ValueError(s)))


def score(pred,key):
    def same(x,y):
        if type(y)==str:return type(x)==str and x==y
        return type(x) in (int,float) and abs(x-y)<=1e-6
    if type(pred)!=dict or set(pred)!=set(key):return dict(tasks=0,fields=0,error='schema')
    bad={}
    for task,want in key.items():
        actual=pred[task]
        if type(actual)!=list or len(actual)!=len(want):
            bad[task]=list(range(len(want)))
        else:
            wrong=[i for i,(x,y) in enumerate(zip(actual,want)) if not same(x,y)]
            if wrong:bad[task]=wrong
    return dict(tasks=len(key)-len(bad),fields=sum(map(len,key.values()))-sum(map(len,bad.values())),wrong=bad)
