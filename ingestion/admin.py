from django.contrib import admin
from .models import (Instrument, InstrumentSourceMapping, BarchartBar, CollectionJob,
                     FuturesContract, FuturesPrice, ForexPrice, OpenInterestRecord,
                     DataQualityLog, SourcePublicationCalendar, DataImportBatch, COTObservation)

admin.site.register(Instrument)
admin.site.register(InstrumentSourceMapping)
admin.site.register((FuturesContract, FuturesPrice, ForexPrice, OpenInterestRecord,
                     DataQualityLog, SourcePublicationCalendar, DataImportBatch))


@admin.register(BarchartBar)
class ReadOnlyResearchAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CollectionJob)
class CollectionJobAdmin(ReadOnlyResearchAdmin):
    list_display = ('id', 'source', 'status', 'started_at', 'finished_at', 'seen', 'created')
    list_filter = ('source', 'status')
    list_select_related = ('source',)
    ordering = ('-started_at',)


@admin.register(COTObservation)
class COTObservationAdmin(ReadOnlyResearchAdmin):
    list_display = ('id', 'market_code', 'source', 'report_type', 'report_date', 'publication_date', 'observed_at')
    list_filter = ('source', 'report_type', 'scope')
    search_fields = ('market_code', 'checksum')
    date_hierarchy = 'report_date'
    list_select_related = ('source', 'job')
    ordering = ('-report_date', '-observed_at')
