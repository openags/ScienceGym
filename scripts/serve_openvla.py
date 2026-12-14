#!/usr/bin/env python3
"""100% Offline HTTP JSON inference server for cached OpenVLA-7B checkpoints on 4090."""
from __future__ import annotations

import argparse
import base64
import importlib.util
import io
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import torch
from PIL import Image


import types


def _load_local_pkg(code_dir: Path):
    pkg = types.ModuleType('prismatic_local')
    pkg.__path__ = [str(code_dir)]
    pkg.__package__ = 'prismatic_local'
    sys.modules['prismatic_local'] = pkg

    mods = {}
    for name in ('configuration_prismatic', 'processing_prismatic', 'modeling_prismatic'):
        full = f'prismatic_local.{name}'
        spec = importlib.util.spec_from_file_location(full, str(code_dir / f'{name}.py'))
        assert spec and spec.loader, f'Cannot load {full}'
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = 'prismatic_local'
        sys.modules[full] = mod
        setattr(pkg, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    return mods['configuration_prismatic'], mods['processing_prismatic'], mods['modeling_prismatic']


def main() -> None:
    ap = argparse.ArgumentParser(description='Serve OpenVLA-7B strictly offline over HTTP JSON (/act, /health)')
    ap.add_argument('--model-path', required=True, help='Local path to openvla-7b checkpoint')
    ap.add_argument('--code-dir', default='/home/amax/data/sjj/openvla/model/openvla-7b',
                    help='Local dir containing configuration_prismatic.py / modeling_prismatic.py / processing_prismatic.py')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8011)
    ap.add_argument('--device', default='cuda:0')
    args = ap.parse_args()

    t0 = time.time()
    code_dir = Path(args.code_dir)
    model_path = Path(args.model_path)
    print(f'[OpenVLA] Loading 100% offline from {model_path} (code_dir={code_dir}) onto {args.device}...', flush=True)

    # Load prismatic custom classes directly from local code_dir as a proper package (zero HF hub calls!)
    cfg_mod, proc_mod, mdl_mod = _load_local_pkg(code_dir)

    from transformers import AutoTokenizer

    img_proc = proc_mod.PrismaticImageProcessor.from_pretrained(str(model_path), local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(str(model_path), local_files_only=True)
    processor = proc_mod.PrismaticProcessor(image_processor=img_proc, tokenizer=tokenizer)

    config = cfg_mod.OpenVLAConfig.from_pretrained(str(model_path), local_files_only=True)
    model = mdl_mod.OpenVLAForActionPrediction.from_pretrained(
        str(model_path),
        config=config,
        torch_dtype=torch.bfloat16,
        low_cpu_mem_usage=True,
        local_files_only=True,
    ).to(args.device)
    model.eval()
    norm_keys = list(getattr(model, 'norm_stats', {}).keys())
    print(f'[OpenVLA] Ready in {time.time() - t0:.1f}s! norm_stats keys={norm_keys[:6]}', flush=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *a) -> None:
            return

        def do_GET(self) -> None:
            if self.path == '/health':
                body = json.dumps({'status': 'ok', 'model': str(model_path), 'norm_keys': norm_keys[:8]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            if self.path != '/act':
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get('Content-Length', 0))
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
            img = Image.open(io.BytesIO(base64.b64decode(payload['image_b64']))).convert('RGB')
            instr = str(payload.get('instruction', 'perform laboratory manipulation'))
            prompt = f'In: What action should the robot take to {instr.lower()}?\nOut:'
            unnorm_key = payload.get('unnorm_key')
            if unnorm_key not in norm_keys:
                unnorm_key = norm_keys[0] if norm_keys else None

            inputs = processor(prompt, img).to(args.device, dtype=torch.bfloat16)
            with torch.inference_mode():
                kw = {'do_sample': False}
                if unnorm_key is not None:
                    kw['unnorm_key'] = unnorm_key
                action = model.predict_action(**inputs, **kw)
            resp = json.dumps({'action': [float(x) for x in action]}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(resp)

    srv = HTTPServer((args.host, args.port), Handler)
    print(f'[OpenVLA] Listening on http://{args.host}:{args.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
