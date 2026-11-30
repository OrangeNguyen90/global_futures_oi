from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .intermarket_research import VERSION, describe_pair, load_pair, run_pair_experiment
from .models import DataSource, MLExperiment
from .research_views import available_series


MODEL_LABELS = {
    'baseline': 'Baseline giữ nguyên OI',
    'single_random_forest': 'Random Forest · một thị trường',
    'single_deep_mlp': 'MLP · một thị trường',
    'single_ensemble': 'Ensemble · một thị trường',
    'pair_random_forest': 'Random Forest · liên thị trường',
    'pair_deep_mlp': 'MLP · liên thị trường',
    'pair_ensemble': 'Ensemble · liên thị trường',
}


class PairForm(forms.Form):
    primary = forms.ChoiceField(label='Thị trường chính')
    peer = forms.ChoiceField(label='Thị trường đối chiếu')

    def __init__(self, *args, series, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [('', 'Chọn thị trường')]
        choices += [(f"{item['source_id']}|{item['report_type']}|{item['market_code']}",
                     f"{item['market_name'] or item['market_code']} ({item['market_code']}) · "
                     f"{item['source__name']} · {item['report_type']} · {item['weeks']} kỳ")
                    for item in series]
        self.fields['primary'].choices = choices
        self.fields['peer'].choices = choices

    def clean(self):
        cleaned = super().clean()
        primary, peer = cleaned.get('primary'), cleaned.get('peer')
        if primary and peer and primary.split('|', 2)[2] == peer.split('|', 2)[2]:
            raise forms.ValidationError('Hãy chọn hai mã thị trường khác nhau.')
        return cleaned


def _pair_arguments(cleaned):
    primary_id, primary_type, primary_market = cleaned['primary'].split('|', 2)
    peer_id, peer_type, peer_market = cleaned['peer'].split('|', 2)
    sources = DataSource.objects.in_bulk([int(primary_id), int(peer_id)])
    if int(primary_id) not in sources or int(peer_id) not in sources:
        raise ValueError('Nguồn đã chọn không còn tồn tại.')
    return (sources[int(primary_id)], primary_market, primary_type,
            sources[int(peer_id)], peer_market, peer_type)


def pair_dashboard(request):
    series = available_series()
    selected_run = request.GET.get('run', '')
    experiments = MLExperiment.objects.filter(methodology_version=VERSION).select_related('source')
    experiment = (experiments.filter(pk=int(selected_run)).first()
                  if selected_run.isdecimal() and len(selected_run) < 10 else None)
    initial = {}
    if experiment:
        lineage = experiment.result.get('lineage', {})
        for role in ('primary', 'peer'):
            item = lineage.get(role, {})
            initial[role] = f"{item.get('source_id')}|{item.get('report_type')}|{item.get('market_code')}"
    bound = 'primary' in request.GET or 'peer' in request.GET
    form = PairForm(request.GET if bound else None, initial=initial, series=series)
    description = experiment.result.get('description') if experiment and not bound else None
    selection = initial if experiment and not bound else None
    error = None
    if bound and form.is_valid():
        try:
            cutoff = timezone.now()
            primary, peer, _ = load_pair(*_pair_arguments(form.cleaned_data), cutoff=cutoff)
            description = describe_pair(primary, peer, cutoff=cutoff)
            selection = form.cleaned_data
        except ValueError as exc:
            error = str(exc)
    metrics = []
    if experiment and experiment.status == 'READY':
        metrics = [{'name': name, 'label': MODEL_LABELS.get(name, name), 'values': values}
                   for name, values in experiment.result['holdout_metrics'].items()]
    market_cards = ([description['primary'], description['peer']]
                    if description and description['status'] != 'INSUFFICIENT_DATA' else [])
    return render(request, 'cot/intermarket_research.html', {
        'series': series, 'form': form, 'description': description, 'selection': selection,
        'error': error, 'experiment': experiment, 'experiments': experiments[:12],
        'metrics': metrics, 'market_cards': market_cards, 'minimum_samples': settings.ML_MIN_SAMPLES,
    })


@staff_member_required
@require_POST
def train_pair(request):
    form = PairForm(request.POST, series=available_series())
    if not form.is_valid():
        messages.error(request, 'Hãy chọn hai thị trường khác nhau từ các chuỗi hiện có.')
        return redirect('intermarket-research')
    try:
        experiment = run_pair_experiment(*_pair_arguments(form.cleaned_data))
    except ValueError as exc:
        messages.error(request, f'Chưa thể chạy nghiên cứu: {exc}')
        return redirect('intermarket-research')
    if experiment.status == 'READY':
        messages.success(request, 'Đã lưu kết quả kiểm định và nguồn gốc dữ liệu của hai chuỗi.')
    else:
        messages.warning(request, experiment.result['reason'])
    return redirect(reverse('intermarket-research') + f'?run={experiment.pk}')
