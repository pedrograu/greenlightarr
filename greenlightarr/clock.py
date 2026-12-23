"""The date and time. Tests replace `now`, so import the module rather than that function."""

from datetime import datetime, timedelta


def now():
    return datetime.now()


def today():
    return now().date()


def in_days(number):
    return today() + timedelta(days=number)
