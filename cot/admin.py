from django.contrib import admin
from .models import AIAnalysisReport, COTPosition, COTReport, DataSource, MLExperiment, SyncRun

admin.site.site_header = 'Global Futures · Quản trị dữ liệu'
admin.site.site_title = 'Futures Research'
admin.site.index_title = 'Nguồn dữ liệu, đồng bộ và nghiên cứu'


class AuditAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DataSource)
class DataSourceAdmin(admin.ModelAdmin):
    list_display = ('name', 'dataset_code', 'is_enabled', 'endpoint', 'updated_at')
    list_filter = ('is_enabled',)
    search_fields = ('name', 'dataset_code', 'endpoint')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(COTReport)
class COTReportAdmin(AuditAdmin):
    list_display = ('market_name', 'market_code', 'source', 'report_type', 'report_date', 'publication_date', 'open_interest')
    list_filter = ('source', 'report_type', 'asset_group')
    search_fields = ('market_code', 'market_name')
    date_hierarchy = 'report_date'
    list_select_related = ('source',)
    list_per_page = 50
    ordering = ('-report_date', 'market_code')


@admin.register(SyncRun)
class SyncRunAdmin(AuditAdmin):
    list_display = ('source', 'status', 'started_at', 'finished_at', 'records_seen', 'records_created', 'records_updated')
    list_filter = ('source', 'status')
    date_hierarchy = 'started_at'
    list_select_related = ('source',)
    ordering = ('-started_at',)


@admin.register(COTPosition)
class COTPositionAdmin(AuditAdmin):
    list_display = ('report', 'trader_group', 'long_position', 'short_position')
    list_filter = ('trader_group', 'report__report_type')
    search_fields = ('report__market_code', 'report__market_name')
    list_select_related = ('report',)


@admin.register(AIAnalysisReport)
class AIReportAdmin(AuditAdmin):
    list_display = ('created_at', 'as_of_report_date', 'market_code', 'model_name', 'status')
    list_filter = ('status',)


@admin.register(MLExperiment)
class MLExperimentAdmin(AuditAdmin):
    list_display = ('id', 'market_code', 'source', 'report_type', 'status', 'created_at', 'methodology_version')
    list_filter = ('status', 'source', 'report_type')
    search_fields = ('market_code', 'dataset_fingerprint')
    date_hierarchy = 'created_at'
    list_select_related = ('source',)
