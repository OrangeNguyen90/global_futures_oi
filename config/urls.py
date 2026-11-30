from django.contrib import admin
from django.urls import path
from cot.views import analytics_dashboard, dashboard, data_health, intermarket_api, intermarket_dashboard, run_cftc_collector, yield_curve_api, rolling_correlation_api
from cot.research_views import research_dashboard, train_research
from cot.intermarket_views import pair_dashboard, train_pair

urlpatterns = [path("admin/", admin.site.urls), path("", dashboard, name="dashboard"), path("analytics/", analytics_dashboard, name="analytics-dashboard"), path("intermarket/", intermarket_dashboard, name="intermarket-dashboard"), path("api/intermarket/", intermarket_api, name="intermarket-api"), path("api/intermarket/rolling/", rolling_correlation_api, name="rolling-correlation-api"), path("api/yield-curve/", yield_curve_api, name="yield-curve-api"), path("data-health/", data_health, name="data-health"), path("data-health/run-cftc/", run_cftc_collector, name="run-cftc-collector")]

urlpatterns += [path('research/', research_dashboard, name='research-dashboard'),
                path('research/train/', train_research, name='train-research'),
                path('intermarket/research/', pair_dashboard, name='intermarket-research'),
                path('intermarket/research/train/', train_pair, name='train-intermarket-research')]
