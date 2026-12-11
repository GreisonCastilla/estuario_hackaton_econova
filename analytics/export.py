"""Escritura de results/ validada contra los esquemas de docs/api/openapi.yaml."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from jsonschema import Draft202012Validator

OPENAPI = Path(__file__).resolve().parent.parent / "docs" / "api" / "openapi.yaml"


class SchemaError(Exception):
    pass


def clean(obj):
    """Convierte tipos numpy/pandas a JSON; NaN/NA -> null. Quita claves privadas (prefijo _)."""
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


class Writer:
    def __init__(self, out_dir: str | Path):
        self.out = Path(out_dir)
        spec = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
        self.spec = spec
        self.written: list[str] = []

    def _validator(self, schema_ref: str, array: bool):
        ref = {"$ref": f"#/components/schemas/{schema_ref}"}
        root = dict(self.spec)
        root.update({"type": "array", "items": ref} if array else ref)
        return Draft202012Validator(root)

    def reset(self):
        """Vacía la carpeta de salida sin borrarla (en Docker es un volumen montado)."""
        self.out.mkdir(parents=True, exist_ok=True)
        for child in self.out.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    def write(self, rel_path: str, payload, schema: str, array: bool = False):
        data = clean(payload)
        errors = sorted(self._validator(schema, array).iter_errors(data), key=lambda e: list(e.path))
        if errors:
            e = errors[0]
            raise SchemaError(f"{rel_path} no cumple {schema}: {e.message} en {list(e.path)}")
        path = self.out / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        self.written.append(rel_path)
