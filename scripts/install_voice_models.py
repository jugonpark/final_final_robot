"""Explicit optional model setup. The default/check mode is completely offline."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from python_controller.voice.transcriber import MODEL_FILES, MODEL_ROOT, MODELS, model_status


def main(argv=None):
    parser = argparse.ArgumentParser(description='D.I.G. optional Korean STT model setup')
    parser.add_argument('--model', choices=MODELS, default='small')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Check local readiness without network (default)')
    mode.add_argument('--download', action='store_true', help='Explicitly download the selected official model')
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT,
                        help='Installation root; the web service uses the default project .tmp/voice-models root')
    args = parser.parse_args(argv)
    if args.download:
        try:
            from huggingface_hub import snapshot_download
            # Direct Hub API avoids an obsolete local_dir_use_symlinks argument in faster-whisper 1.2.1.
            snapshot_download(repo_id=f'Systran/faster-whisper-{args.model}',
                              local_dir=str(args.model_root / args.model),
                              allow_patterns=[*MODEL_FILES, 'preprocessor_config.json'])
        except ImportError:
            print('Install requirements-voice.txt before downloading a voice model.', file=sys.stderr)
            return 1
        except Exception:
            print('Model download failed or incomplete. Check network access and rerun explicitly.', file=sys.stderr)
            return 1
    status = model_status(args.model_root, args.model)
    print(json.dumps({'model': args.model, **status}, ensure_ascii=False))
    return 0 if status['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
