"""Auditable CFTC-pair analysis and retrospective intermarket OI research."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal

import numpy as np
from django.conf import settings
from django.utils import timezone

from .ml_research import FEATURES, LOOKBACK, MODEL_CONFIG, _features, _fit_predict, _scores, verified_history
from .models import MLExperiment


VERSION = 'intermarket-oi-v1'
CHANGE_THRESHOLD = 1.0  # percentage points of OI change; display convention
HIGHLIGHT_THRESHOLD = 10.0
CORRELATION_WEEKS = 20
FRESH_DAYS = 14  # operational convention, not an official CFTC schedule
LIMITATION = (
    'Nghiên cứu hồi cứu theo ngày báo cáo; không chứng minh các phiên bản đã có '
    'vào từng thời điểm lịch sử. OI đo số hợp đồng đang mở, không xác định hướng giá. '
    'Các ngưỡng chỉ là quy ước mô tả, không phải khuyến nghị giao dịch.'
)

# Descriptive name-based labels only. Unknown or ambiguous names stay unclassified.
MARKET_PATTERNS = (
    ('Lãi suất và trái phiếu', 'Trái phiếu kho bạc', r'\b(?:TREASURY|T-NOTE|T-BOND)\b'),
    ('Lãi suất và trái phiếu', 'Lãi suất ngắn hạn', r'\b(?:SOFR|EURODOLLAR|FED FUNDS)\b'),
    ('Chỉ số cổ phiếu', 'Chỉ số chứng khoán', r'\b(?:S&P|NASDAQ|DOW JONES|RUSSELL|NIKKEI)\b'),
    ('Tiền tệ', 'Tiền tệ quốc gia', r'\b(?:EURO FX|JAPANESE YEN|BRITISH POUND|CANADIAN DOLLAR|AUSTRALIAN DOLLAR|SWISS FRANC)\b'),
    ('Tiền tệ', 'Chỉ số USD', r'\bU\.S\. DOLLAR INDEX\b'),
    ('Tài sản số', 'Bitcoin', r'\bBITCOIN\b'),
    ('Tài sản số', 'Ether', r'\b(?:ETHER|ETHEREUM)\b'),
    ('Năng lượng', 'Dầu thô', r'\b(?:CRUDE OIL|BRENT)\b'),
    ('Năng lượng', 'Khí tự nhiên', r'\bNATURAL GAS\b'),
    ('Năng lượng', 'Sản phẩm dầu', r'\b(?:HEATING OIL|GASOLINE)\b'),
    ('Kim loại', 'Kim loại quý', r'\b(?:GOLD|SILVER|PLATINUM|PALLADIUM)\b'),
    ('Kim loại', 'Kim loại cơ bản', r'\bCOPPER\b'),
    ('Nông sản và chăn nuôi', 'Ngũ cốc', r'\b(?:CORN|WHEAT)\b'),
    ('Nông sản và chăn nuôi', 'Hạt có dầu', r'\bSOYBEANS?\b'),
    ('Nông sản và chăn nuôi', 'Nông sản mềm', r'\b(?:COCOA|COFFEE|SUGAR|COTTON)\b'),
    ('Nông sản và chăn nuôi', 'Chăn nuôi', r'\b(?:CATTLE|HOGS?)\b'),
)


def classify_market(name):
    return classify_market_detail(name)[0]


def classify_market_detail(name):
    matches = [(group, subgroup) for group, subgroup, pattern in MARKET_PATTERNS
               if re.search(pattern, name.upper())]
    groups = {group for group, _ in matches}
    subgroups = {subgroup for _, subgroup in matches}
    if len(groups) != 1:
        return 'Chưa phân loại', 'Chưa xác định'
    return next(iter(groups)), next(iter(subgroups)) if len(subgroups) == 1 else 'Chưa xác định'


def _aligned(primary, peer):
    left = {row['date']: row for row in primary}
    right = {row['date']: row for row in peer}
    return [{'date': day, 'primary': left[day], 'peer': right[day]}
            for day in sorted(left.keys() & right.keys())]


def _direction(change):
    if change >= CHANGE_THRESHOLD:
        return 'Tăng OI'
    if change <= -CHANGE_THRESHOLD:
        return 'Giảm OI'
    return 'Ít thay đổi'


def _exact_change(current, previous):
    # Preserve the stored decimal values at classification and highlight thresholds.
    current_oi = Decimal(str(current.get('oi_exact', current['oi'])))
    previous_oi = Decimal(str(previous.get('oi_exact', previous['oi'])))
    return (current_oi / previous_oi - 1) * 100


def describe_pair(primary, peer, *, cutoff):
    """Describe the latest aligned weekly change, with its exact evidence."""
    aligned = _aligned(primary, peer)
    result = {'status': 'INSUFFICIENT_DATA', 'aligned_weeks': len(aligned),
              'limitation': LIMITATION, 'correlation': None,
              'correlation_minimum': CORRELATION_WEEKS}
    if len(aligned) < 2 or aligned[-1]['date'] - aligned[-2]['date'] != timedelta(days=7):
        result['reason'] = 'Cần ít nhất hai kỳ trùng ngày liên tiếp, cách nhau đúng 7 ngày.'
        return result

    previous, current = aligned[-2:]
    primary_change = _exact_change(current['primary'], previous['primary'])
    peer_change = _exact_change(current['peer'], previous['peer'])
    primary_direction, peer_direction = _direction(primary_change), _direction(peer_change)
    if primary_direction == peer_direction == 'Tăng OI':
        outlook = 'Cùng mở rộng OI'
    elif primary_direction == peer_direction == 'Giảm OI':
        outlook = 'Cùng thu hẹp OI'
    elif {primary_direction, peer_direction} == {'Tăng OI', 'Giảm OI'}:
        outlook = 'Phân kỳ OI'
    else:
        outlook = 'Biến động OI chưa đồng thuận'
    current_day = timezone.localtime(cutoff).date()
    age = (current_day - current['date']).days
    latest_for_both = current['date'] == primary[-1]['date'] == peer[-1]['date']
    historical = age > FRESH_DAYS or not latest_for_both
    result.update(status='HISTORICAL' if historical else 'OK', outlook=outlook,
                  report_date=current['date'].isoformat(), previous_date=previous['date'].isoformat(),
                  age_days=age, latest_for_both=latest_for_both,
                  freshness_days=FRESH_DAYS, change_threshold=CHANGE_THRESHOLD,
                  highlight_threshold=HIGHLIGHT_THRESHOLD)
    for role, change, direction in (('primary', primary_change, primary_direction),
                                    ('peer', peer_change, peer_direction)):
        row, old = current[role], previous[role]
        name = row.get('market_name', '')
        published = row.get('publication_date')
        previous_published = old.get('publication_date')
        classification, subclassification = classify_market_detail(name)
        result[role] = {'name': name, 'classification': classification, 'subclassification': subclassification,
                        'market_code': row.get('market_code', ''),
                        'source_name': row.get('source_name', ''), 'report_type': row.get('report_type', ''),
                        'oi': row.get('oi_exact', row['oi']), 'previous_oi': old.get('oi_exact', old['oi']),
                        'change_pct': float(change),
                        'direction': direction, 'highlight': abs(change) >= HIGHLIGHT_THRESHOLD,
                        'observation_id': row['id'], 'previous_observation_id': old['id'],
                        'publication_date': published.isoformat() if published else None,
                        'previous_publication_date': previous_published.isoformat() if previous_published else None}

    recent = aligned[-(CORRELATION_WEEKS + 1):]
    if (len(recent) == CORRELATION_WEEKS + 1 and
            all(b['date'] - a['date'] == timedelta(days=7) for a, b in zip(recent, recent[1:]))):
        changes = [[(b[role]['oi'] / a[role]['oi'] - 1) * 100
                    for a, b in zip(recent, recent[1:])] for role in ('primary', 'peer')]
        if np.std(changes[0]) > 0 and np.std(changes[1]) > 0:
            value = float(np.corrcoef(changes)[0, 1])
            if np.isfinite(value):
                result['correlation'] = {'value': value, 'weeks': CORRELATION_WEEKS,
                                         'start': recent[0]['date'].isoformat(),
                                         'end': recent[-1]['date'].isoformat()}
    return result


def supervised_pair(primary, peer):
    """Build same-report-date features and next-week primary OI targets."""
    aligned = _aligned(primary, peer)
    x, y, dates = [], [], []
    for index in range(LOOKBACK, len(aligned) - 1):
        window = aligned[index - LOOKBACK:index + 1]
        primary_features = _features([row['primary'] for row in window])
        peer_features = _features([row['peer'] for row in window])
        if (primary_features is None or peer_features is None or
                aligned[index + 1]['date'] - aligned[index]['date'] != timedelta(days=7)):
            continue
        x.append(np.r_[primary_features, peer_features])
        y.append((aligned[index + 1]['primary']['oi'] / aligned[index]['primary']['oi'] - 1) * 100)
        dates.append({'feature_date': aligned[index]['date'].isoformat(),
                      'target_date': aligned[index + 1]['date'].isoformat()})
    return (np.asarray(x, dtype=float).reshape(-1, 2 * len(FEATURES)),
            np.asarray(y, dtype=float), dates)


def _both_predictions(x_train, y_train, x_test):
    width = len(FEATURES)
    single, single_notices = _fit_predict(x_train[:, :width], y_train, x_test[:, :width])
    pair, pair_notices = _fit_predict(x_train, y_train, x_test)
    predictions = {'baseline': single['baseline']}
    for name in ('random_forest', 'deep_mlp', 'ensemble'):
        predictions['single_' + name] = single[name]
        predictions['pair_' + name] = pair[name]
    notices = ['Chuỗi chính: ' + notice for notice in single_notices]
    notices += ['Liên thị trường: ' + notice for notice in pair_notices]
    return predictions, notices


def evaluate_pair(primary, peer, *, minimum_samples=None):
    """Select on temporal CV; require a separate holdout to beat single-series models."""
    import sklearn
    from sklearn.model_selection import TimeSeriesSplit

    x, y, dates = supervised_pair(primary, peer)
    minimum = settings.ML_MIN_SAMPLES if minimum_samples is None else max(80, minimum_samples)
    result = {'status': 'INSUFFICIENT_DATA', 'sample_count': len(y),
              'aligned_weeks': len(_aligned(primary, peer)), 'minimum_samples': minimum,
              'features': ['primary_' + name for name in FEATURES] + ['peer_' + name for name in FEATURES],
              'methodology_version': VERSION, 'validation_mode': 'retrospective_report_order',
              'model_config': MODEL_CONFIG, 'libraries': {'scikit_learn': sklearn.__version__, 'numpy': np.__version__},
              'limitation': LIMITATION}
    if len(y) < minimum:
        result['reason'] = f'Cần {minimum} mẫu cặp hợp lệ; hiện có {len(y)}. Mỗi mẫu cần 9 kỳ trùng ngày liên tiếp và kỳ mục tiêu kế tiếp.'
        return result

    holdout = max(12, len(y) // 5)
    development_end = len(y) - holdout - 1
    x_dev, y_dev = x[:development_end], y[:development_end]
    names = ('baseline', 'single_random_forest', 'single_deep_mlp', 'single_ensemble',
             'pair_random_forest', 'pair_deep_mlp', 'pair_ensemble')
    pooled, truths, folds, notices = {name: [] for name in names}, [], [], []
    for train, valid in TimeSeriesSplit(n_splits=3, gap=1).split(x_dev):
        predictions, warnings = _both_predictions(x_dev[train], y_dev[train], x_dev[valid])
        notices.extend(warnings)
        truths.extend(y_dev[valid])
        for name in names:
            pooled[name].extend(predictions[name])
        folds.append({'train_samples': len(train), 'validation_samples': len(valid),
                      'last_train_target': dates[train[-1]]['target_date'],
                      'first_validation_feature': dates[valid[0]]['feature_date']})
    cv = {name: _scores(np.asarray(truths), pooled[name]) for name in names}
    candidate = min(names, key=lambda name: cv[name]['mae_pp'])
    predictions, warnings = _both_predictions(x_dev, y_dev, x[-holdout:])
    notices.extend(warnings)
    holdout_metrics = {name: _scores(y[-holdout:], predictions[name]) for name in names}
    single_best = min(holdout_metrics[name]['mae_pp'] for name in names if not name.startswith('pair_'))
    accepted = candidate.startswith('pair_') and holdout_metrics[candidate]['mae_pp'] < single_best and not notices
    result.update(status='READY', candidate=candidate, acceptance_gate_passed=accepted,
                  cv_metrics=cv, holdout_metrics=holdout_metrics, holdout_samples=holdout,
                  holdout_start=dates[-holdout]['target_date'], holdout_end=dates[-1]['target_date'],
                  last_training_target=dates[development_end - 1]['target_date'],
                  first_holdout_feature=dates[-holdout]['feature_date'], folds=folds,
                  purge_samples=1, warnings=sorted(set(notices)), forecast=None)

    aligned = _aligned(primary, peer)
    if accepted and aligned and aligned[-1]['date'] == primary[-1]['date'] == peer[-1]['date']:
        window = aligned[-LOOKBACK - 1:]
        if len(window) == LOOKBACK + 1:
            a, b = (_features([row[role] for row in window]) for role in ('primary', 'peer'))
            if a is not None and b is not None:
                latest, warnings = _both_predictions(x, y, np.r_[a, b].reshape(1, -1))
                if warnings:
                    result['acceptance_gate_passed'] = False
                    result['warnings'] = sorted(set(result['warnings'] + warnings))
                else:
                    change = float(latest[candidate][0])
                    if change > -100:
                        result['forecast'] = {'model': candidate, 'change_pct_estimate': change,
                                              'oi_estimate': primary[-1]['oi'] * (1 + change / 100),
                                              'feature_report_date': aligned[-1]['date'].isoformat(),
                                              'target_report_date': (aligned[-1]['date'] + timedelta(days=7)).isoformat(),
                                              'is_observed_fact': False}
    json.dumps(result, allow_nan=False)
    return result


def load_pair(primary_source, primary_market, primary_type, peer_source, peer_market, peer_type, *, cutoff):
    if primary_market == peer_market:
        raise ValueError('Hãy chọn hai mã thị trường khác nhau.')
    primary, primary_lineage, _ = verified_history(primary_source, primary_market, primary_type, cutoff)
    peer, peer_lineage, _ = verified_history(peer_source, peer_market, peer_type, cutoff)
    return primary, peer, {'primary': primary_lineage, 'peer': peer_lineage}


def run_pair_experiment(primary_source, primary_market, primary_type, peer_source, peer_market, peer_type, *, cutoff=None):
    cutoff = cutoff or timezone.now()
    primary, peer, lineage = load_pair(primary_source, primary_market, primary_type,
                                       peer_source, peer_market, peer_type, cutoff=cutoff)
    result = evaluate_pair(primary, peer)
    result['lineage'] = lineage
    result['description'] = describe_pair(primary, peer, cutoff=cutoff)
    if result.get('forecast'):
        result['forecast']['relative_to_cutoff'] = (
            'HISTORICAL_ESTIMATE' if result['forecast']['target_report_date'] <= timezone.localtime(cutoff).date().isoformat()
            else 'NEXT_REPORT_ESTIMATE')
    fingerprint = hashlib.sha256(json.dumps(lineage, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    json.dumps(result, allow_nan=False)
    return MLExperiment.objects.create(source=primary_source, market_code=primary_market, report_type=primary_type,
                                       methodology_version=VERSION, data_cutoff=cutoff, status=result['status'],
                                       dataset_fingerprint=fingerprint,
                                       observation_ids=[row['id'] for row in primary] + [row['id'] for row in peer],
                                       result=result)
