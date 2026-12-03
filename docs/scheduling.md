# Scheduled jobs

HCMS runs its scheduled jobs inside the application process (django-apscheduler, started by `core/scheduler.py`). The times are set in `rules.SCHEDULE`. No separate cron entry is needed.

## Bed-day charges (`post_bed_days`)
Runs every day at 00:05 local time. It charges every admitted patient for each calendar day of the stay up to today (provisional service charges). The job runs as the first active user holding the bed-day posting capability (BILLING or ADMIN role). Running it more than once a day is safe: a day is charged only once. The discharge day is not charged.

Every run writes an audit entry (`wards.bed_days_run`), even when nothing is charged. If no active user holds the capability, the run posts nothing and logs an error on the `hcms.cron` logger.

The management command `manage.py post_bed_days --as-user <email>` runs the same charge on demand, for example to catch up after the server was down. The ward board shows the time of the last run.

## Checking the scheduler
Each run is recorded by django-apscheduler. If the ward board shows no run for more than a day, check that the application server is running and look for `hcms.cron` errors in its log.
