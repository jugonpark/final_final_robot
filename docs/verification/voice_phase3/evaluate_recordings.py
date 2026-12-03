"""Offline, read-only assessment. Never repairs text or emits robot commands.

Provide a CSV manifest with explicit expected features. Missing recordings remain
UNVERIFIED. Results from real STT can be imported without running inference again.
"""
import argparse
import csv
import json
from pathlib import Path
import re
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[3]


def canonical(text):
    return re.sub(r'[\s.,!?。？！]','',text.lower().replace('센티미터','cm'))


def distance(a,b):
    row=list(range(len(b)+1))
    for i,left in enumerate(a,1):
        new=[i]
        for j,right in enumerate(b,1):new.append(min(row[j]+1,new[j-1]+1,row[j-1]+(left!=right)))
        row=new
    return row[-1]


def score_text(reference,hypothesis,labels):
    directions={'앞으로':'forward','뒤로':'backward','왼쪽으로':'left','오른쪽으로':'right',
                '전진':'forward','후진':'backward','왼쪽':'left','오른쪽':'right'}
    actual_directions=[directions[x] for x in re.findall('|'.join(directions),hypothesis)]
    quantities=re.findall(r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(센티미터|밀리미터|킬로미터|미터|cm|mm|km|m)',hypothesis,re.I)
    aliases={'센티미터':'cm','밀리미터':'mm','킬로미터':'km','미터':'m'}
    numbers=[x[0] for x in quantities];units=[aliases.get(x[1],x[1].lower()) for x in quantities]
    order=[f'{d}:{n}:{u}' for d,n,u in zip(actual_directions,numbers,units)] if len(actual_directions)==len(numbers) else []
    normalized_reference=canonical(reference);normalized_hypothesis=canonical(hypothesis)
    ref_words=reference.lower().replace('센티미터','cm').split()
    hyp_words=hypothesis.lower().replace('센티미터','cm').split()
    result={'reference':reference,'hypothesis':hypothesis,
        'sentence_error':normalized_reference!=normalized_hypothesis,
        'cer_unit_equivalent':distance(normalized_reference,normalized_hypothesis)/max(1,len(normalized_reference)),
        'whitespace_wer':distance(ref_words,hyp_words)/max(1,len(ref_words)),
        'observed_directions':actual_directions,'observed_numbers':numbers,'observed_units':units,
        'observed_order':order}
    for name,expected_key,actual in [('directions_correct','expected_directions',actual_directions),
        ('distance_numbers_correct','expected_numbers',numbers),('units_correct','expected_units',units),
        ('complex_order_correct','expected_order',order)]:
        expected=labels.get(expected_key)
        result[name]=actual==expected if expected else None
    fragments=labels.get('expected_negation_fragments')
    result['negation_preserved']=all(canonical(x) in normalized_hypothesis for x in fragments) if fragments else None
    return result


def percentile(values,p):
    values=sorted(values)
    if not values:return None
    index=(len(values)-1)*p;lower=int(index);upper=min(len(values)-1,lower+1)
    return values[lower]+(values[upper]-values[lower])*(index-lower)


def summarize(rows):
    output={}
    for model in sorted({x['model'] for x in rows}):
        data=[x for x in rows if x['model']==model and x['status']!='UNVERIFIED']
        timing=[x['seconds'] for x in data if x.get('seconds') is not None]
        metrics={'n':len(data),'unverified':sum(x['model']==model and x['status']=='UNVERIFIED' for x in rows),
            'http_or_stt_failures':sum(x['status']!='ready' for x in data),
            'latency_seconds':{'p50':percentile(timing,.5),'p95':percentile(timing,.95),'max':max(timing) if timing else None}}
        for metric in ('sentence_error','directions_correct','distance_numbers_correct','units_correct','complex_order_correct','negation_preserved'):
            values=[x[metric] for x in data if x.get(metric) is not None]
            metrics[metric]={'scored':len(values),'true':sum(values),'rate':statistics.mean(values) if values else None}
        for metric in ('cer_unit_equivalent','whitespace_wer'):
            values=[x[metric] for x in data if metric in x]
            metrics[metric]=statistics.mean(values) if values else None
        output[model]=metrics
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--responses',type=Path,help='Phase 3 raw events.jsonl; imports primary real STT responses')
    parser.add_argument('--infer',action='store_true',help='Explicitly run local Base/Small on existing recordings')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if bool(args.responses)==bool(args.infer):parser.error('Choose exactly one of --responses or --infer')
    cases=list(csv.DictReader(args.manifest.open(encoding='utf-8-sig',newline='')))
    for case in cases:
        for key in ('expected_directions','expected_numbers','expected_units','expected_order','expected_negation_fragments'):
            case[key]=json.loads(case.get(key) or '[]')
    rows=[]
    def scored(case,model,text,status,seconds,**extra):
        metadata={k:case.get(k,'') for k in ('case_id','source_kind','speaker_id','speech_rate','mic_distance_cm','noise')}
        return {**metadata,'model':model,'status':status,'seconds':seconds,**score_text(case['reference'],text,case),**extra}
    if args.responses:
        by_id={x['case_id']:x for x in cases}
        for line in args.responses.read_text(encoding='utf-8').splitlines():
            event=json.loads(line)
            if event.get('event')!='stt_primary':continue
            case=by_id[event['case']];result=event.get('result',{})
            rows.append(scored(case,event['model'],result.get('text',''),result.get('status','error'),event['seconds'],http=event['http']))
    else:
        sys.path.insert(0,str(ROOT))
        import psutil
        from python_controller.voice.transcriber import Transcriber,VoiceError
        for model in ('base','small'):
            transcriber=Transcriber();proc=psutil.Process()
            for case in cases:
                audio=Path(case.get('audio') or '__UNRECORDED__')
                if not audio.is_absolute():audio=args.manifest.parent/audio
                if not audio.is_file():
                    rows.append({'case_id':case['case_id'],'model':model,'status':'UNVERIFIED','reason':'recording missing'})
                    continue
                before=proc.cpu_times();start=time.monotonic()
                try:text=transcriber.transcribe(audio.read_bytes(),model);status='ready'
                except VoiceError as exc:text='';status=exc.code
                after=proc.cpu_times()
                rows.append(scored(case,model,text,status,time.monotonic()-start,
                    cpu_seconds=after.user+after.system-before.user-before.system,rss_after_bytes=proc.memory_info().rss))
            del transcriber
    output={'scope':'Offline literal feature assessment; no transcript repair or execution. Unit spelling aliases only.',
            'limits':'Korean word numbers and paraphrases need human review. Missing feature labels are unscored. WER uses whitespace tokens.',
            'rows':rows,'summary':summarize(rows)}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(output['summary'],ensure_ascii=False,indent=2))


if __name__=='__main__':main()
