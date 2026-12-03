"""Extra 100 real fresh browser loads with console errors, against a running isolated Lab."""
import argparse
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse
from lab import Journal,browser_loads

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--url',required=True);p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    journal=Journal(args.out)
    try:browser_loads(SimpleNamespace(authority=urlparse(args.url).netloc,log=journal,health=lambda:{'scope':'external console probe'}),100,fresh=True)
    finally:journal.close()
