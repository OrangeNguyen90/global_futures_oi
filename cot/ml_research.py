"""Retrospective, one-report OI research from revalidated database revisions only."""
from __future__ import annotations

import hashlib
import json
import warnings
from datetime import timedelta

import numpy as np
from django.conf import settings
from django.utils import timezone

from ingestion.models import COTObservation
from ingestion.service import normalize, payload_checksum
from .models import MLExperiment
from .services import CFTCClient, DATASETS

VERSION = 'oi-ensemble-v1'
LOOKBACK = 8
FEATURES = [f'oi_return_lag_{i}_pct' for i in range(LOOKBACK)] + [
    'return_mean_4_pct', 'return_std_4_pct', 'oi_vs_mean_8_pct']
MODEL_CONFIG = {
    'random_forest': {'n_estimators': 80, 'max_depth': 5, 'min_samples_leaf': 5, 'random_state': 42, 'n_jobs': 1},
    'deep_mlp': {'hidden_layer_sizes': [32, 16], 'activation': 'relu', 'solver': 'adam', 'alpha': 0.1,
                 'max_iter': 500, 'shuffle': False, 'early_stopping': False, 'random_state': 42},
}
LIMITATION = (
    'Đánh giá hồi cứu theo ngày báo cáo; không chứng minh dữ liệu đã có tại thời điểm lịch sử. '
    'Ngày công bố chưa biết giữ trống. Dự báo là ước lượng nghiên cứu, không phải dữ kiện đã xác minh.'
)


def verified_history(source, market_code, report_type, cutoff):
    """Validate integrity, normalization, identity and known availability before use."""
    if timezone.is_naive(cutoff) or cutoff > timezone.now():
        raise ValueError('Cần mốc thời gian có múi giờ và không ở tương lai')
    dataset = next((key for key, (_, code) in DATASETS.items() if code == source.dataset_code), None)
    expected_type = {'financial': 'tff'}.get(dataset, dataset)
    if (not dataset or report_type != expected_type or not source.is_enabled
            or source.endpoint != f'{CFTCClient.base_url}/{source.dataset_code}.json'
            or not source.license_name.strip()):
        raise ValueError('Nguồn, giấy phép hoặc loại báo cáo chưa đáp ứng điều kiện xác minh')
    query = COTObservation.objects.filter(
        source=source, market_code=market_code, report_type=report_type, scope='futures_only',
        observed_at__lte=cutoff, report_date__lte=cutoff.date(),
        job__status='success', job__finished_at__lte=cutoff,
    ).select_related('job').order_by('-report_date', '-observed_at', '-pk')
    rows = list(query[:settings.ML_MAX_OBSERVATIONS + 1])
    truncated = len(rows) > settings.ML_MAX_OBSERVATIONS
    latest = {}
    for observation in rows[:settings.ML_MAX_OBSERVATIONS]:
        latest.setdefault(observation.report_date, observation)
    history, manifest = [], []
    for observation in sorted(latest.values(), key=lambda item: item.report_date):
        values = normalize(observation.payload, source, dataset)
        if (payload_checksum(observation.payload) != observation.checksum
                or values != observation.normalized
                or values['market_code'] != market_code
                or values['report_date'] != observation.report_date.isoformat()
                or values['publication_date'] != (observation.publication_date.isoformat() if observation.publication_date else None)
                or observation.job.source_id != source.pk):
            raise ValueError('Checksum, danh tính hoặc dữ liệu chuẩn hóa của phiên bản không khớp')
        if observation.publication_date and observation.publication_date > cutoff.date():
            continue
        oi = float(values['open_interest'])
        if not np.isfinite(oi) or oi <= 0:
            raise ValueError('OI phải hữu hạn và dương để tính tỷ suất thay đổi')
        history.append({'date': observation.report_date, 'oi': oi, 'oi_exact': values['open_interest'],
                        'id': observation.pk,
                        'market_name': values['market_name'],
                        'publication_date': observation.publication_date,
                        'market_code': market_code, 'source_name': source.name,
                        'report_type': report_type})
        manifest.append({
            'id': observation.pk, 'checksum': observation.checksum,
            'report_date': observation.report_date.isoformat(),
            'publication_date': values['publication_date'], 'observed_at': observation.observed_at.isoformat(),
            'job_id': observation.job_id, 'job_status': observation.job.status,
            'job_finished_at': observation.job.finished_at.isoformat(),
        })
    lineage = {'source_id': source.pk, 'endpoint': source.endpoint, 'license': source.license_name,
               'report_type': report_type, 'market_code': market_code, 'scope': 'futures_only',
               'revisions': manifest, 'truncated': truncated}
    fingerprint = hashlib.sha256(json.dumps(lineage, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return history, lineage, fingerprint


def _features(window):
    if any((right['date'] - left['date']).days != 7 for left, right in zip(window, window[1:])):
        return None
    oi = np.array([row['oi'] for row in window], dtype=float)
    returns = (oi[1:] / oi[:-1] - 1) * 100
    result = np.r_[returns[::-1], returns[-4:].mean(), returns[-4:].std(), (oi[-1] / oi[-8:].mean() - 1) * 100]
    return result if np.isfinite(result).all() else None


def supervised_samples(history):
    """Each feature ends at t; label is t+7 days. Never fill gaps or zero values."""
    features, targets, dates = [], [], []
    for index in range(LOOKBACK, len(history) - 1):
        window = history[index - LOOKBACK:index + 1]
        row = _features(window)
        if row is None or history[index + 1]['date'] - history[index]['date'] != timedelta(days=7):
            continue
        features.append(row)
        targets.append((history[index + 1]['oi'] / history[index]['oi'] - 1) * 100)
        dates.append({'feature_date': history[index]['date'].isoformat(),
                      'target_date': history[index + 1]['date'].isoformat()})
    return np.asarray(features, dtype=float).reshape(-1, len(FEATURES)), np.asarray(targets), dates


def _models():
    from sklearn.compose import TransformedTargetRegressor
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return {
        'random_forest': RandomForestRegressor(**MODEL_CONFIG['random_forest']),
        'deep_mlp': TransformedTargetRegressor(
            regressor=make_pipeline(StandardScaler(), MLPRegressor(**MODEL_CONFIG['deep_mlp'])),
            transformer=StandardScaler()),
    }


def _fit_predict(x_train, y_train, x_test):
    from sklearn.exceptions import ConvergenceWarning
    predictions, notices = {'baseline': np.zeros(len(x_test))}, []
    for name, model in _models().items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always', ConvergenceWarning)
            model.fit(x_train, y_train)
        if any(issubclass(item.category, ConvergenceWarning) for item in caught):
            notices.append(f'{name}: chưa hội tụ trong giới hạn số vòng lặp')
        predictions[name] = model.predict(x_test)
    predictions['ensemble'] = (predictions['random_forest'] + predictions['deep_mlp']) / 2
    if any(not np.isfinite(value).all() for value in predictions.values()):
        raise ValueError('Mô hình trả về giá trị không hữu hạn')
    return predictions, notices


def _scores(actual, predicted):
    error = np.asarray(predicted) - actual
    return {'mae_pp': float(np.mean(np.abs(error))), 'rmse_pp': float(np.sqrt(np.mean(error ** 2))),
            'direction_accuracy': float(np.mean(np.sign(predicted) == np.sign(actual)))}


def evaluate(history, *, minimum_samples=None):
    from sklearn.model_selection import TimeSeriesSplit
    import sklearn

    x, y, dates = supervised_samples(history)
    minimum = settings.ML_MIN_SAMPLES if minimum_samples is None else max(80, minimum_samples)
    result = {'status': 'INSUFFICIENT_DATA', 'sample_count': len(y), 'observation_count': len(history),
              'minimum_samples': minimum, 'features': FEATURES, 'methodology_version': VERSION,
              'limitation': LIMITATION, 'validation_mode': 'retrospective_report_order',
              'model_config': MODEL_CONFIG,
              'libraries': {'scikit_learn': sklearn.__version__, 'numpy': np.__version__}}
    if len(y) < minimum:
        result['reason'] = f'Cần ít nhất {minimum} mẫu liên tiếp theo tuần; hiện có {len(y)} mẫu hợp lệ.'
        return result
    holdout = max(12, len(y) // 5)
    development_end = len(y) - holdout - 1  # purge the label adjacent to the holdout
    x_dev, y_dev = x[:development_end], y[:development_end]
    pooled = {name: [] for name in ('baseline', 'random_forest', 'deep_mlp', 'ensemble')}
    truths, folds, notices = [], [], []
    for train, valid in TimeSeriesSplit(n_splits=3, gap=1).split(x_dev):
        predictions, notes = _fit_predict(x_dev[train], y_dev[train], x_dev[valid])
        notices.extend(notes)
        truths.extend(y_dev[valid])
        for name, predicted in predictions.items():
            pooled[name].extend(predicted)
        folds.append({'train_samples': len(train), 'validation_samples': len(valid),
                      'last_train_target': dates[train[-1]]['target_date'],
                      'first_validation_feature': dates[valid[0]]['feature_date']})
    cv = {name: _scores(np.asarray(truths), predicted) for name, predicted in pooled.items()}
    candidate = min(cv, key=lambda name: cv[name]['mae_pp'])
    test_predictions, notes = _fit_predict(x_dev, y_dev, x[-holdout:])
    notices.extend(notes)
    test = {name: _scores(y[-holdout:], predicted) for name, predicted in test_predictions.items()}
    accepted = (candidate != 'baseline' and test[candidate]['mae_pp'] < test['baseline']['mae_pp'] and not notices)
    chosen = candidate if accepted else 'baseline'
    forecast = None
    last_features = _features(history[-LOOKBACK - 1:])
    if last_features is not None:
        if chosen == 'baseline':
            change = 0.0
        else:
            predictions, notes = _fit_predict(x, y, last_features.reshape(1, -1))
            notices.extend(notes)
            if notes:
                chosen, accepted = 'baseline', False
            change = float(predictions[chosen][0])
        if change > -100:
            forecast = {'model': chosen, 'change_pct_estimate': change,
                        'oi_estimate': history[-1]['oi'] * (1 + change / 100),
                        'feature_report_date': history[-1]['date'].isoformat(),
                        'target_report_date': (history[-1]['date'] + timedelta(days=7)).isoformat(),
                        'is_observed_fact': False}
    result.update({
        'status': 'READY', 'candidate': candidate, 'selected_model': chosen, 'acceptance_gate_passed': accepted,
        'cv_metrics': cv, 'holdout_metrics': test, 'holdout_samples': holdout,
        'folds': folds, 'purge_samples': 1, 'ensemble_weights': {'random_forest': 0.5, 'deep_mlp': 0.5},
        'holdout_start': dates[-holdout]['target_date'], 'holdout_end': dates[-1]['target_date'],
        'last_training_target': dates[development_end - 1]['target_date'],
        'first_holdout_feature': dates[-holdout]['feature_date'],
        'warnings': sorted(set(notices)), 'forecast': forecast,
        'holdout_predictions': [dict(dates[index], actual_change_pct=float(y[index]),
            predicted_change_pct=float(test_predictions[candidate][offset]), model=candidate)
            for offset, index in enumerate(range(len(y) - holdout, len(y)))],
    })
    # NaN / Infinity must never enter a JSON response or saved research result.
    json.dumps(result, allow_nan=False)
    return result


def run_experiment(source, market_code, report_type, *, cutoff=None):
    cutoff = cutoff or timezone.now()
    history, lineage, fingerprint = verified_history(source, market_code, report_type, cutoff)
    result = evaluate(history)
    result['lineage'] = lineage
    if result.get('forecast'):
        result['forecast']['relative_to_cutoff'] = (
            'HISTORICAL_ESTIMATE' if result['forecast']['target_report_date'] <= cutoff.date().isoformat()
            else 'NEXT_REPORT_ESTIMATE')
    return MLExperiment.objects.create(
        source=source, market_code=market_code, report_type=report_type, data_cutoff=cutoff,
        status=result['status'], dataset_fingerprint=fingerprint,
        observation_ids=[row['id'] for row in history], result=result)
