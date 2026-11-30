from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, OuterRef, Subquery
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from ingestion.models import COTObservation
from .ml_research import run_experiment
from .models import DataSource, MLExperiment
from .services import DATASETS


def available_series():
    eligible = COTObservation.objects.filter(
        source__is_enabled=True, source__dataset_code__in=[code for _, code in DATASETS.values()],
        job__status='success', scope='futures_only',
    )
    latest = eligible.filter(source_id=OuterRef('source_id'), report_type=OuterRef('report_type'),
                             market_code=OuterRef('market_code')).order_by('-report_date', '-observed_at', '-pk')
    return list(eligible.values('source_id', 'source__name', 'report_type', 'market_code').annotate(
        weeks=Count('report_date', distinct=True),
        market_name=Subquery(latest.values('normalized__market_name')[:1]),
    ).order_by('source__name', 'market_code', 'report_type'))


class ResearchForm(forms.Form):
    series = forms.ChoiceField(label='Chuỗi dữ liệu nghiên cứu')

    def __init__(self, *args, series, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['series'].choices = [
            (f"{item['source_id']}|{item['report_type']}|{item['market_code']}",
             f"{item['market_name'] or item['market_code']} ({item['market_code']}) · {item['source__name']} · {item['report_type']} · {item['weeks']} kỳ đã lưu")
            for item in series]


def research_dashboard(request):
    from django.conf import settings
    series = available_series()
    experiments = MLExperiment.objects.select_related('source').filter(methodology_version='oi-ensemble-v1')
    selected = request.GET.get('run', '')
    experiment = experiments.filter(pk=int(selected)).first() if selected.isdecimal() and len(selected) < 10 else experiments.first()
    return render(request, 'cot/research.html', {
        'series': series, 'form': ResearchForm(series=series), 'experiment': experiment,
        'experiments': experiments[:12], 'minimum_samples': settings.ML_MIN_SAMPLES,
        'minimum_weeks': settings.ML_MIN_SAMPLES + 9,
    })


@staff_member_required
@require_POST
def train_research(request):
    form = ResearchForm(request.POST, series=available_series())
    if not form.is_valid():
        messages.error(request, 'Chọn một chuỗi CFTC đã lưu và nguồn đang hoạt động.')
        return redirect('research-dashboard')
    source_id, report_type, market = form.cleaned_data['series'].split('|', 2)
    try:
        experiment = run_experiment(DataSource.objects.get(pk=source_id), market, report_type)
    except (ValueError, DataSource.DoesNotExist) as exc:
        messages.error(request, f'Chưa thể chạy nghiên cứu: {exc}')
        return redirect('research-dashboard')
    if experiment.status == 'READY':
        messages.success(request, 'Đã lưu kết quả kiểm định và nguồn gốc dữ liệu.')
    else:
        messages.warning(request, experiment.result['reason'])
    return redirect(reverse('research-dashboard') + f'?run={experiment.pk}')
