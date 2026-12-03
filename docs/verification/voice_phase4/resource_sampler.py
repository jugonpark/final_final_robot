"""Measure Windows process trees outside the controller's Python interpreter/GIL."""
import json
import os
from pathlib import Path
import time


def sample(parent_pid,folder,stop):
    import psutil
    folder=Path(folder);parent=psutil.Process(parent_pid);previous={};last=time.monotonic()
    psutil.cpu_percent(percpu=True)
    with (folder/'resources.jsonl').open('w',encoding='utf-8',buffering=1) as f:
        while not stop.wait(1):
            before=time.monotonic();current={};items=[]
            try:processes=[parent,*parent.children(recursive=True)]
            except psutil.Error:break
            now=time.monotonic()
            for proc in processes:
                if proc.pid==os.getpid():continue
                try:
                    cpu=proc.cpu_times();total=cpu.user+cpu.system;current[proc.pid]=total
                    name=proc.name();items.append({'pid':proc.pid,'name':name,'group':'python' if name.lower().startswith('python') else 'browser_helper',
                        'cpu_percent_one_core':max(0,total-previous.get(proc.pid,total))/(now-last)*100,
                        'rss':proc.memory_info().rss,'threads':proc.num_threads()})
                except psutil.Error:pass
            try:mode=(folder/'mode.txt').read_text(encoding='utf-8')
            except OSError:mode='follow'
            f.write(json.dumps({'event':'resource_detail','mono':now,'wall':time.time(),'mode':mode,
                'cores':psutil.cpu_percent(percpu=True),'processes':items,'sampling_ms':(time.monotonic()-before)*1000})+'\n')
            previous=current;last=now
