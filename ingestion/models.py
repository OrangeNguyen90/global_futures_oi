from django.db import models


class CollectionJob(models.Model):
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=20, default='running')
    seen = models.PositiveIntegerField(default=0)
    created = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    input_metadata = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['source'], condition=models.Q(status='running'),
            name='one_running_collection_per_source')]


class DataCollectionJob(CollectionJob):
    """Compatibility name for the Phase 2 contract; reuses the existing table."""

    class Meta:
        proxy = True
        verbose_name = 'Data collection job'
        verbose_name_plural = 'Data collection jobs'


class COTObservation(models.Model):
    """Append-only revisions; availability starts at first observation, never guessed."""
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    job = models.ForeignKey(CollectionJob, on_delete=models.PROTECT)
    report_type = models.CharField(max_length=20)
    scope = models.CharField(max_length=20, default='futures_only')
    market_code = models.CharField(max_length=80)
    report_date = models.DateField()
    publication_date = models.DateField(null=True)
    observed_at = models.DateTimeField(auto_now_add=True)
    checksum = models.CharField(max_length=64)
    payload = models.JSONField()
    normalized = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'report_type', 'scope', 'market_code', 'report_date', 'checksum'], name='unique_cot_observation_revision')]
        indexes = [models.Index(fields=['source', 'market_code', 'report_date']), models.Index(fields=['observed_at'])]


class Instrument(models.Model):
    market_id = models.CharField(max_length=80, unique=True)
    name = models.CharField(max_length=255)
    asset_class = models.CharField(max_length=40)
    metadata = models.JSONField(default=dict)
    exchange = models.CharField(max_length=80, blank=True, default='')
    currency = models.CharField(max_length=12, blank=True, default='')
    contract_multiplier = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    price_unit = models.CharField(max_length=40, blank=True, default='')
    trading_timezone = models.CharField(max_length=64, blank=True, default='UTC')
    trading_session = models.CharField(max_length=120, blank=True, default='')


class InstrumentSourceMapping(models.Model):
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT)
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    symbol = models.CharField(max_length=80)
    verified_at = models.DateTimeField(null=True)
    evidence_url = models.URLField(blank=True)
    source_symbol = models.CharField(max_length=80, blank=True, default='')
    contract_code = models.CharField(max_length=80, blank=True, default='')
    contract_month = models.CharField(max_length=12, blank=True, default='')
    expiration_date = models.DateField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    verification_status = models.CharField(max_length=20, default='UNVERIFIED')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'symbol'], name='unique_verified_source_symbol')]
        indexes = [models.Index(fields=['instrument', 'verification_status']), models.Index(fields=['source', 'symbol'])]

    @property
    def is_verified(self):
        return self.verification_status == 'VERIFIED' and self.verified_at is not None and bool(self.evidence_url)


class BarchartBar(models.Model):
    mapping = models.ForeignKey(InstrumentSourceMapping, on_delete=models.PROTECT)
    job = models.ForeignKey(CollectionJob, on_delete=models.PROTECT)
    series_kind = models.CharField(max_length=20, choices=[('contract', 'Contract'), ('continuous', 'Continuous')])
    report_date = models.DateField()
    published_at = models.DateTimeField(null=True)
    observed_at = models.DateTimeField(auto_now_add=True)
    open = models.DecimalField(max_digits=28, decimal_places=10)
    high = models.DecimalField(max_digits=28, decimal_places=10)
    low = models.DecimalField(max_digits=28, decimal_places=10)
    close = models.DecimalField(max_digits=28, decimal_places=10)
    volume = models.BigIntegerField(null=True)
    open_interest = models.BigIntegerField(null=True)
    checksum = models.CharField(max_length=64)
    payload = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['mapping', 'series_kind', 'report_date', 'checksum'], name='unique_barchart_bar_revision')]
        indexes = [models.Index(fields=['mapping', 'report_date'])]


class FuturesContract(models.Model):
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name='futures_contracts')
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    source_identifier = models.CharField(max_length=120)
    contract_code = models.CharField(max_length=80)
    contract_month = models.CharField(max_length=12, blank=True, default='')
    expiration_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=12, blank=True, default='')
    multiplier = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    observation_date = models.DateField(null=True, blank=True)
    source_timestamp = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    revision = models.PositiveIntegerField(default=1)
    lineage = models.JSONField(default=dict)
    validation_status = models.CharField(max_length=20, default='UNVALIDATED')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('source', 'source_identifier', 'contract_code'), name='unique_futures_contract_source_code')]
        indexes = [models.Index(fields=('instrument', 'expiration_date')), models.Index(fields=('observation_date',))]


class FuturesPrice(models.Model):
    contract = models.ForeignKey(FuturesContract, on_delete=models.PROTECT, related_name='prices')
    observation_date = models.DateField()
    source_timestamp = models.DateTimeField(null=True, blank=True)
    publication_timestamp = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    open = models.DecimalField(max_digits=28, decimal_places=10, null=True, blank=True)
    high = models.DecimalField(max_digits=28, decimal_places=10, null=True, blank=True)
    low = models.DecimalField(max_digits=28, decimal_places=10, null=True, blank=True)
    close = models.DecimalField(max_digits=28, decimal_places=10, null=True, blank=True)
    volume = models.BigIntegerField(null=True, blank=True)
    open_interest = models.BigIntegerField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    lineage = models.JSONField(default=dict)
    validation_status = models.CharField(max_length=20, default='UNVALIDATED')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('contract', 'observation_date', 'revision'), name='unique_futures_price_revision')]
        indexes = [models.Index(fields=('contract', 'observation_date')), models.Index(fields=('observation_date',))]


class ForexPrice(models.Model):
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name='forex_prices')
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    observation_date = models.DateField()
    source_symbol = models.CharField(max_length=80)
    source_timestamp = models.DateTimeField(null=True, blank=True)
    publication_timestamp = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    open = models.DecimalField(max_digits=28, decimal_places=12, null=True, blank=True)
    high = models.DecimalField(max_digits=28, decimal_places=12, null=True, blank=True)
    low = models.DecimalField(max_digits=28, decimal_places=12, null=True, blank=True)
    close = models.DecimalField(max_digits=28, decimal_places=12, null=True, blank=True)
    volume = models.BigIntegerField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    lineage = models.JSONField(default=dict)
    validation_status = models.CharField(max_length=20, default='UNVALIDATED')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('source', 'source_symbol', 'observation_date', 'revision'), name='unique_forex_price_revision')]
        indexes = [models.Index(fields=('source_symbol', 'observation_date')), models.Index(fields=('observation_date',))]


class TreasuryYieldObservation(models.Model):
    """Point-in-time yield observations imported from an authorized source.

    A series code is source-defined; this model deliberately does not seed or
    infer Treasury tenors.  Each revision keeps the source/publication lineage
    needed for as-of analytics.
    """

    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT, related_name='treasury_yields')
    series_code = models.CharField(max_length=80)
    observation_date = models.DateField()
    value = models.DecimalField(max_digits=20, decimal_places=8)
    source_timestamp = models.DateTimeField(null=True, blank=True)
    publication_timestamp = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    revision = models.PositiveIntegerField(default=1)
    lineage = models.JSONField(default=dict)
    validation_status = models.CharField(max_length=20, default='UNVALIDATED')
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('source', 'series_code', 'observation_date', 'revision'), name='unique_treasury_yield_revision')]
        indexes = [models.Index(fields=('series_code', 'observation_date')), models.Index(fields=('observation_date',))]


class OpenInterestRecord(models.Model):
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name='open_interest_records')
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    observation_date = models.DateField()
    publication_timestamp = models.DateTimeField(null=True, blank=True)
    source_timestamp = models.DateTimeField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    open_interest = models.DecimalField(max_digits=28, decimal_places=4)
    revision = models.PositiveIntegerField(default=1)
    lineage = models.JSONField(default=dict)
    validation_status = models.CharField(max_length=20, default='UNVALIDATED')

    class Meta:
        constraints = [models.UniqueConstraint(fields=('instrument', 'source', 'observation_date', 'revision'), name='unique_oi_record_revision')]
        indexes = [models.Index(fields=('instrument', 'observation_date')), models.Index(fields=('observation_date',))]


class DataQualityLog(models.Model):
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    job = models.ForeignKey(CollectionJob, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    code = models.CharField(max_length=80)
    severity = models.CharField(max_length=20, default='ERROR')
    message = models.TextField()
    record_locator = models.JSONField(default=dict)
    raw_payload = models.JSONField(default=dict)
    resolved = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=('source', 'created_at')), models.Index(fields=('severity', 'resolved'))]


class SourcePublicationCalendar(models.Model):
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT, related_name='publication_calendar')
    dataset_code = models.CharField(max_length=80)
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)
    expected_time = models.TimeField(null=True, blank=True)
    timezone_name = models.CharField(max_length=64, default='UTC')
    grace_hours = models.PositiveSmallIntegerField(default=48)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('source', 'dataset_code', 'effective_from'), name='unique_source_publication_calendar')]


class DataImportBatch(models.Model):
    source = models.ForeignKey('cot.DataSource', on_delete=models.PROTECT)
    file_name = models.CharField(max_length=255)
    checksum = models.CharField(max_length=64)
    file_size = models.PositiveBigIntegerField(default=0)
    content_type = models.CharField(max_length=120, blank=True, default='')
    status = models.CharField(max_length=20, default='PREVIEW')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    records_seen = models.PositiveIntegerField(default=0)
    records_created = models.PositiveIntegerField(default=0)
    records_duplicate = models.PositiveIntegerField(default=0)
    records_error = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('source', 'checksum'), name='unique_import_source_checksum')]
