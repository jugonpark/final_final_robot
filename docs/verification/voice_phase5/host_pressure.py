"""Read-only OS memory snapshots; attach only to explicitly owned experiment PIDs."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import time
import psutil


class PerformanceInfo(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in (
        'CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache',
        'KernelTotal','KernelPaged','KernelNonpaged','PageSize')]+[(name,wintypes.DWORD) for name in (
        'HandleCount','ProcessCount','ThreadCount')]


def main(args):
    parent=psutil.Process(args.parent)
    assert 'voice_phase5/run.py' in ' '.join(parent.cmdline()).replace('\\','/')
    worker=psutil.Process(args.worker);assert worker.ppid()==parent.pid
    end=time.monotonic()+args.seconds
    with args.out.open('w',encoding='utf-8',buffering=1) as f:
        while parent.is_running() and time.monotonic()<end:
            row=dict(mono=time.monotonic(),wall=time.time(),memory=psutil.virtual_memory()._asdict(),processes=[])
            info=PerformanceInfo();info.cb=ctypes.sizeof(info)
            if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info),info.cb):
                row['windows']={name:getattr(info,name) for name,_ in info._fields_ if name!='cb'}
            for p in (parent,worker):
                try:row['processes'].append(dict(pid=p.pid,memory=p.memory_info()._asdict(),threads=p.num_threads()))
                except psutil.Error:pass
            f.write(json.dumps(row)+'\n');time.sleep(5)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--parent',type=int,required=True);p.add_argument('--worker',type=int,required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=1300);main(p.parse_args())
