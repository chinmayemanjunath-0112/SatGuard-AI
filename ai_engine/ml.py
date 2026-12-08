"""Machine-learning anomaly detection (scikit-learn Isolation Forest).

Pipeline
--------
1. ``generate_training_data``  - runs the telemetry simulator for several virtual
   satellites. NORMAL data covers varied orbits, seasons, payload on/off,
   power-saving and safe mode. A separate labelled set contains simulated faults
   (solar degradation, load spike, thermal failure, comm degradation, attitude
   drift) used only to *evaluate* the model.
2. ``train`` - fits one ``StandardScaler + IsolationForest`` per subsystem group
   (power, thermal, comm, attitude) on normal data. A single forest over all
   features dilutes a shift in one parameter; per-subsystem forests detect it and
   also tell us *which subsystem* is affected. Each subsystem's alert threshold
   comes from held-out normal satellites (controls the false alarm rate). Metrics
   (precision / recall / F1) are computed on the labelled fault set.
   Why hybrid? An Isolation Forest isolates *unusual combinations* well, but a
   value far outside the training range lands in the same leaf as the training
   extreme and gets only a slightly higher score (it cannot extrapolate). So each
   subsystem detector is IF **plus** a statistical envelope: per-parameter
   z-scores (vs. normal behaviour, sunlit/eclipse separately) with limits calibrated
   on held-out normal satellites. The larger of the two normalised ratios wins.
3. ``score_docs`` - scores real telemetry documents. ``anomaly_score`` is
   0.5 * max_k(score_k / threshold_k): normalised so that 0.5 == alert threshold,
   values above 0.5 are anomalous, 1.0 is twice the threshold.
4. Explanation - for every sample we compute robust z-scores of each feature against
   the normal-data statistics (separately for sunlit / eclipse) and report the
   parameters with the largest deviation as the likely cause.

Retrain:  python manage.py train_anomaly_model   (or the button on the AI page).
"""
import json
import logging
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import joblib
import numpy as np
from django.conf import settings
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from core import orbital as orb
from telemetry.simulator import VirtualSat, step

log = logging.getLogger("satguard.ml")

SUBSYSTEM_FEATURES = {
    "POWER": ["battery_voltage", "battery_pct", "battery_rate_pct_min", "current_a", "power_consumption_w",
              "solar_power_w", "in_eclipse"],
    "THERMAL": ["temp_internal", "temp_external", "temp_battery", "power_consumption_w", "in_eclipse"],
    "COMM": ["signal_residual_db", "snr_db", "station_elevation_deg"],
    "ATTITUDE": ["roll", "pitch", "yaw", "angular_velocity"],
}
FEATURES = list(dict.fromkeys(f for fs in SUBSYSTEM_FEATURES.values() for f in fs))   # union, ordered
EXPLAIN_FEATURES = [f for f in FEATURES if f not in ("in_eclipse", "snr_db", "station_elevation_deg")]
PARAM_SUBSYSTEM = {f: sub for sub, fs in SUBSYSTEM_FEATURES.items() for f in fs}
PARAM_SUBSYSTEM.update({"power_consumption_w": "POWER"})
# minimum std used for z-scores (avoids huge z from nearly constant features)
MIN_STD = {"battery_voltage": 0.05, "battery_pct": 1.0, "battery_rate_pct_min": 0.05, "current_a": 0.2,
           "power_consumption_w": 0.8, "solar_power_w": 1.5, "temp_internal": 1.0, "temp_external": 3.0,
           "temp_battery": 1.0, "signal_residual_db": 0.8, "roll": 0.1, "pitch": 0.1, "yaw": 0.1,
           "angular_velocity": 0.01, "in_eclipse": 1.0, "snr_db": 3.0, "station_elevation_deg": 20.0}
ALERT_LEVEL = 0.5   # normalised anomaly score at which a sample is flagged
FAULT_SCENARIOS = ["POWER_FAULT", "LOAD_SPIKE", "THERMAL_FAULT", "COMM_FAULT", "ATTITUDE_FAULT"]
TRAIN_STATIONS = [
    SimpleNamespace(code="T1", latitude=13.0, longitude=77.6, altitude_m=900, min_elevation_deg=5.0),
    SimpleNamespace(code="T2", latitude=78.2, longitude=15.4, altitude_m=0, min_elevation_deg=5.0),
    SimpleNamespace(code="T3", latitude=20.7, longitude=-156.4, altitude_m=0, min_elevation_deg=5.0),
    SimpleNamespace(code="T4", latitude=-31.9, longitude=115.9, altitude_m=0, min_elevation_deg=5.0),
]
MODEL_FILE = "anomaly_model.joblib"
METRICS_FILE = "anomaly_metrics.json"
_cache = {"mtime": None, "bundle": None}


def model_path():
    return settings.ML_MODEL_DIR / MODEL_FILE


def doc_to_row(doc):
    return [float(doc.get(f, 0.0) or 0.0) for f in FEATURES]


# ----------------------------------------------------------------- data generation
def _random_sat(rng, idx, ):
    return VirtualSat(
        satellite_id=f"TRAIN-{idx}", altitude_km=rng.uniform(450, 750), eccentricity=rng.uniform(0, 0.003),
        inclination_deg=rng.uniform(30, 99), raan_deg=rng.uniform(0, 360), phase_deg=rng.uniform(0, 360),
        # hardware class of the fleet: same bus design, small unit-to-unit spread
        solar_max_w=rng.uniform(57, 63), payload_power_w=rng.uniform(11, 13), battery_capacity_wh=rng.uniform(76, 84),
        battery_soc=rng.uniform(80, 98),
    )


def _is_observable_fault(doc):
    """Ground-truth label: 1 only once the fault's *effect* is visible in telemetry.

    (A thermal fault has no effect on temperature in its first minutes; a comm
    fault can only be seen while the satellite is in contact with a station.)
    """
    sev, sc = doc["fault_severity"], doc["scenario"]
    if sc == "POWER_FAULT":
        return int(sev >= 0.6 and not doc["in_eclipse"])
    if sc == "THERMAL_FAULT":
        return int(doc["temp_internal"] > 30.0)
    if sc == "COMM_FAULT":
        return int(sev >= 0.5 and doc["station_elevation_deg"] >= 5.0)   # a station must be in view
    if sc in ("LOAD_SPIKE", "ATTITUDE_FAULT"):
        return int(sev >= 0.5)
    return 0


# Every operating mode a real satellite can sit in for hours (so each is "normal" to the model):
# (operating_mode, power_saving, payload_active)
OPERATING_MODES = [("NOMINAL", False, True), ("NOMINAL", False, False), ("NOMINAL", True, True),
                   ("NOMINAL", True, False), ("SAFE", True, False)]
MODE_BLOCK_STEPS = 150          # 2.5 simulated hours per operating-mode block


def _run(v, t0, n_steps, rng, mode_changes, fault=None, dt=60.0):
    rows, labels = [], []
    t = t0
    offset = rng.randrange(len(OPERATING_MODES))
    for i in range(n_steps):
        if mode_changes and i % MODE_BLOCK_STEPS == 0:    # cycle through ALL modes (random start) so each is covered
            v.operating_mode, v.power_saving, v.payload_active = OPERATING_MODES[(offset + i // MODE_BLOCK_STEPS) % len(OPERATING_MODES)]
        if fault and i == fault["start"]:
            v.scenario, v.fault_started_unix = fault["name"], t
        doc = step(v, t, dt, TRAIN_STATIONS)
        t += dt
        rows.append(doc)
        labels.append(_is_observable_fault(doc))
    return rows, labels


def generate_training_data(hours=48, n_sats=8, seed=42):
    """Return (normal_docs_by_sat, labelled_fault_docs, labels)."""
    rng = random.Random(seed)
    base = orb.EPOCH_UNIX + rng.uniform(0, 330) * 86400
    steps = int(hours * 60)
    normal = []
    for i in range(n_sats):
        v = _random_sat(rng, i)
        # random-day offset per satellite -> different sun geometry / eclipse seasons
        rows, _ = _run(v, base + rng.uniform(0, 30) * 86400, steps, rng, mode_changes=True)
        normal.append(rows[120:])  # drop the warm-up transient
    fault_docs, fault_labels = [], []
    for j, name in enumerate(FAULT_SCENARIOS * 2):
        v = _random_sat(rng, 100 + j)
        rows, labels = _run(v, base + rng.uniform(0, 60) * 86400, 600, rng, mode_changes=False,
                            fault={"name": name, "start": 240})
        fault_docs += rows[120:]
        fault_labels += labels[120:]
    return normal, fault_docs, fault_labels


# ----------------------------------------------------------------- training
def _stats(X, eclipse_idx):
    out = {}
    for flag in (0, 1):
        sel = X[X[:, eclipse_idx] == flag]
        if len(sel) < 30:
            sel = X
        out[str(flag)] = {f: (float(np.mean(sel[:, k])), float(max(np.std(sel[:, k]), MIN_STD[f])))
                          for k, f in enumerate(FEATURES)}
    return out


def _zscores(doc, stats):
    flag = "1" if doc.get("in_eclipse") else "0"
    out = {}
    for f in EXPLAIN_FEATURES:
        mean, std = stats[flag][f]
        out[f] = (float(doc.get(f, 0.0) or 0.0) - mean) / std
    return out


def _envelope_ratio(docs, stats, z_thr):
    """Per subsystem: max over its parameters of |z| / calibrated limit. 1.0 == at the limit."""
    out = {sub: np.zeros(len(docs)) for sub in SUBSYSTEM_FEATURES}
    for i, d in enumerate(docs):
        for f, z in _zscores(d, stats).items():
            sub = PARAM_SUBSYSTEM[f]
            out[sub][i] = max(out[sub][i], abs(z) / z_thr[f])
    return out


def train(hours=48, n_sats=8, seed=42, save=True):
    """Train + calibrate + evaluate. Returns the bundle (also saved to ml_models/)."""
    normal, fault_docs, fault_labels = generate_training_data(hours, n_sats, seed)
    n_val = max(1, n_sats // 4)
    train_docs = [d for rows in normal[:-n_val] for d in rows]
    val_docs = [d for rows in normal[-n_val:] for d in rows]     # held-out satellites -> unbiased thresholds
    X_train = np.array([doc_to_row(d) for d in train_docs])
    X_val = np.array([doc_to_row(d) for d in val_docs])
    X_f = np.array([doc_to_row(d) for d in fault_docs])
    models, thresholds = {}, {}
    val_ratio = np.zeros(len(X_val))
    f_ratio = np.zeros(len(X_f))
    f_by_sub = {}
    stats = _stats(X_train, FEATURES.index("in_eclipse"))
    zmax = {f: 0.0 for f in EXPLAIN_FEATURES}                 # envelope calibration on held-out normals
    for d in val_docs:
        for f, z in _zscores(d, stats).items():
            zmax[f] = max(zmax[f], abs(z))
    z_thr = {f: round(zmax[f] * 1.25 + 0.5, 3) for f in EXPLAIN_FEATURES}
    env_val = _envelope_ratio(val_docs, stats, z_thr)
    env_f = _envelope_ratio(fault_docs, stats, z_thr)
    for sub, feats in SUBSYSTEM_FEATURES.items():
        idx = [FEATURES.index(f) for f in feats]
        m = make_pipeline(StandardScaler(), IsolationForest(n_estimators=100, max_samples=512,
                                                            contamination="auto", random_state=seed, n_jobs=1))
        m.fit(X_train[:, idx])
        v = -m.score_samples(X_val[:, idx])
        thr = float(np.quantile(v, 0.9995) + 0.02)                  # tiny false-alarm rate by construction
        fs = -m.score_samples(X_f[:, idx])
        models[sub], thresholds[sub] = m, thr
        val_ratio = np.maximum(val_ratio, np.maximum(v / thr, env_val[sub]))
        f_ratio = np.maximum(f_ratio, np.maximum(fs / thr, env_f[sub]))
    y_true = np.array(fault_labels)
    y_all = np.concatenate([y_true, np.zeros(len(val_ratio), dtype=int)])
    r_all = np.concatenate([f_ratio, val_ratio])
    y_pred = (r_all >= 1.0).astype(int)
    p, r, f1, _ = precision_recall_fscore_support(y_all, y_pred, average="binary", zero_division=0)
    per_fault = {}
    for name in FAULT_SCENARIOS:
        sel = [i for i, d in enumerate(fault_docs) if d["scenario"] == name and fault_labels[i] == 1]
        per_fault[name] = round(float(np.mean(f_ratio[sel] >= 1.0)), 3) if sel else None
    now = datetime.now(timezone.utc)
    bundle = {
        "models": models, "thresholds": thresholds, "features": FEATURES, "subsystem_features": SUBSYSTEM_FEATURES,
        "threshold": ALERT_LEVEL, "stats": stats, "z_thresholds": z_thr,
        "metrics": {"precision": round(float(p), 4), "recall": round(float(r), 4), "f1": round(float(f1), 4),
                    "false_alarm_rate": round(float(np.mean(val_ratio >= 1.0)), 4),
                    "recall_by_fault": per_fault, "train_samples": int(len(X_train)),
                    "validation_samples": int(len(X_val)), "fault_samples": int(len(X_f)), "seed": seed},
        "trained_at": now.isoformat(), "version": now.strftime("%Y%m%d%H%M%S"),
    }
    if save:
        settings.ML_MODEL_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, model_path(), compress=3)
        meta = {k: v for k, v in bundle.items() if k not in ("models", "stats")}
        (settings.ML_MODEL_DIR / METRICS_FILE).write_text(json.dumps(meta, indent=2))
        _cache.update(mtime=None, bundle=None)
    log.info("Anomaly model trained: %s", bundle["metrics"])
    return bundle


def load_bundle(auto_train=True):
    path = model_path()
    if not path.exists():
        if not auto_train:
            return None
        log.warning("No trained model found - training a default one (takes a few seconds).")
        return train()
    mtime = path.stat().st_mtime
    if _cache["bundle"] is None or _cache["mtime"] != mtime:
        _cache["bundle"] = joblib.load(path)
        _cache["mtime"] = mtime
    return _cache["bundle"]


def model_info():
    b = load_bundle(auto_train=False)
    if b is None:
        return None
    return {"version": b["version"], "trained_at": b["trained_at"], "threshold": b["threshold"],
            "metrics": b["metrics"], "features": b["features"], "subsystem_features": b["subsystem_features"]}


# ----------------------------------------------------------------- scoring / explanation
def explain(doc, stats, subsystem=None, top=3):
    """Largest standardised deviations (z-scores vs. normal behaviour), optionally within one subsystem."""
    flag = "1" if doc.get("in_eclipse") else "0"
    out = []
    for f in EXPLAIN_FEATURES:
        if subsystem and PARAM_SUBSYSTEM[f] != subsystem:
            continue
        mean, std = stats[flag][f]
        val = float(doc.get(f, 0.0) or 0.0)
        out.append({"parameter": f, "z": round((val - mean) / std, 2), "value": round(val, 3),
                    "subsystem": PARAM_SUBSYSTEM[f]})
    out.sort(key=lambda d: abs(d["z"]), reverse=True)
    return out[:top]


def score_docs(docs):
    """Score telemetry docs -> list of dicts (score, is_anomaly, top_parameters, subsystem)."""
    if not docs:
        return []
    b = load_bundle()
    X = np.array([doc_to_row(d) for d in docs])
    env = _envelope_ratio(docs, b["stats"], b["z_thresholds"])
    ratios = {}
    for sub, feats in b["subsystem_features"].items():
        idx = [b["features"].index(f) for f in feats]
        if_ratio = -b["models"][sub].score_samples(X[:, idx]) / b["thresholds"][sub]
        ratios[sub] = np.maximum(if_ratio, env[sub])
    results = []
    for i, d in enumerate(docs):
        sub_ratio = {sub: float(r[i]) for sub, r in ratios.items()}
        worst = max(sub_ratio, key=sub_ratio.get)
        score = ALERT_LEVEL * sub_ratio[worst]
        is_anom = bool(score >= ALERT_LEVEL)
        top = explain(d, b["stats"], subsystem=worst if is_anom else None)
        results.append({
            "anomaly_score": round(float(score), 4), "threshold": ALERT_LEVEL, "is_anomaly": is_anom,
            "top_parameters": top, "subsystem": worst if is_anom else None,
            "subsystem_scores": {k: round(ALERT_LEVEL * v, 3) for k, v in sub_ratio.items()},
            "model_version": b["version"],
        })
    return results
