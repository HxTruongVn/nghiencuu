"""Local reliability estimates for explicitly reviewed, single-document votes."""
from contextlib import closing
import sqlite3

import cv2
import numpy as np

from studio.data.storage import data_dir
from .geometry import _safe_order, quad_iou


def similarity(proposal, final):
    """Normalise corner and side errors by the shorter side of the target."""
    a, b = _safe_order(proposal), _safe_order(final)
    if a is None or b is None:
        return 0.
    sides = np.roll(b, -1, axis=0) - b
    lengths = np.linalg.norm(sides, axis=1)
    scale = max(1., float(lengths.min()) * .08)
    normals = sides[:, ::-1] * [-1, 1] / np.maximum(lengths[:, None], 1)
    delta = a - b
    corners = np.linalg.norm(delta, axis=1)
    edges = np.abs(((delta + np.roll(delta, -1, axis=0)) * normals).sum(axis=1)) / 2
    return float(np.clip(.5*quad_iou(a,b) + .25*np.exp(-corners/scale).mean()
                         + .25*np.exp(-edges/scale).mean(), 0, 1))


def _connect():
    return sqlite3.connect(data_dir() / "crop_votes.sqlite3", timeout=.25)


def learn(template, proposals, final):
    target = _safe_order(final)
    if (not proposals or target is None or not np.isfinite(target).all()
            or not cv2.isContourConvex(target) or cv2.contourArea(target) < 100):
        return
    rows = [(template, key, similarity(q, target)) for key, q in proposals.items()]
    with closing(_connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS votes (
            template TEXT, source TEXT, quality REAL, n INTEGER,
            PRIMARY KEY(template, source))""")
        db.executemany("""INSERT INTO votes VALUES (?,?,?,1)
            ON CONFLICT(template,source) DO UPDATE SET
            quality=quality+(excluded.quality-quality)/min(20,n+1), n=n+1""", rows)


def weights(template):
    try:
        if not (data_dir() / "crop_votes.sqlite3").exists():
            return {}
        with closing(_connect()) as db:
            rows = db.execute("SELECT source,quality,n FROM votes WHERE template=?",
                              (template,)).fetchall()
        return {key: float(np.clip(1 + (quality-.65)*2*min(n/10, 1), .4, 1.7))
                for key, quality, n in rows if n >= 3}
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return {}


def reset():
    with closing(_connect()) as db, db:
        db.execute("DROP TABLE IF EXISTS votes")
