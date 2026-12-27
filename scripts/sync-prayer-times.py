"""Fetch the exact IGMG times for Traun; never calculate or offset prayer times."""
import argparse
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

CITY = 32  # Stable ID in our own published data; the website checks it
IGMG_CITY = 119000166  # IGMG's ID for Traun (AT) since 2026-12-26, previously 32
API = f'https://www.igmg.org/wp-json/igmg-gebetszeiten/v1/month?city={IGMG_CITY}&lang=tr&month='
PAGE = 'https://www.igmg.org/tr/namaz-takvimi/'
HIJRI_API = 'https://nv-api.com/getTimes/1480'  # IGMG has no Hijri date; only hDate is read from here
SOURCE_KEYS = {'imsak': 'fajr', 'gunes': 'sunrise', 'ogle': 'dhuhr', 'ikindi': 'asr', 'aksam': 'maghrib', 'yatsi': 'ishaa'}
KEYS = tuple(SOURCE_KEYS)


def get_json(url):
    request = Request(url, headers={'User-Agent': 'ALIF-Traun-PrayerTimes/1.0', 'Accept': 'application/json'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch():
    this_month = datetime.now(ZoneInfo('Europe/Vienna')).date().replace(day=1)
    next_month = (this_month + timedelta(days=32)).replace(day=1)
    rows = []
    for month in (this_month, next_month):
        source = get_json(API + month.strftime('%Y-%m'))
        city = source['city']
        if (city.get('name'), city.get('cc')) != ('Traun', 'AT'):  # IGMG may renumber its IDs
            raise ValueError(f'Source returned another city: {city}')
        rows += [{'date': day['date'], **{key: day['times'][name] for key, name in SOURCE_KEYS.items()}} for day in source['days']]
    return {'CityInfo': {'id': str(CITY), 'name': 'Traun'}, 'Info': {'Status': 'Success'}, 'PrayerTimes': rows}


def add_hijri(rows):
    try:
        hijri = {row['date']: row['hDate'] for row in get_json(HIJRI_API)['PrayerTimes']}
    except Exception as error:
        print('Hijri dates unavailable:', error)
        return
    for row in rows:
        if row['date'] in hijri:
            row['hDate'] = hijri[row['date']]


def validate(payload):
    if str(payload.get('CityInfo', {}).get('id')) != str(CITY) or payload.get('Info', {}).get('Status') != 'Success':
        raise ValueError('Source did not return successful Traun data')
    rows = payload.get('PrayerTimes')
    if not isinstance(rows, list) or not rows:
        raise ValueError('Empty prayer calendar')
    seen = set()
    for row in rows:
        day = date.fromisoformat(row['date'])
        if day.isoformat() != row['date'] or day in seen:
            raise ValueError('Invalid or duplicated source date')
        seen.add(day)
        previous = -1
        for key in KEYS:
            value = row.get(key)
            if not isinstance(value, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value):
                raise ValueError(f'Invalid source time: {key}')
            h, m = map(int, value.split(':'))
            minutes = h * 60 + m
            if minutes <= previous:
                raise ValueError('Source times are not ordered')
            previous = minutes
    today = datetime.now(ZoneInfo('Europe/Vienna')).date()
    if today not in seen or today + timedelta(days=1) not in seen:
        raise ValueError('Source is missing today or tomorrow; retain last good data')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='data/traun.json')
    args = parser.parse_args()
    for attempt in range(3):
        try:
            payload = fetch()
            validate(payload)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    add_hijri(payload['PrayerTimes'])
    payload['_alif'] = {
        'sourceUrl': PAGE,
        'sourceApi': API,
        'fetchedAt': datetime.now(timezone.utc).isoformat(),
        'timeZone': 'Europe/Vienna',
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(output)
    today = datetime.now(ZoneInfo('Europe/Vienna')).date().isoformat()
    row = next(row for row in payload['PrayerTimes'] if row['date'] == today)
    print('IGMG Traun source synchronized:', today, ', '.join(f'{key}={row[key]}' for key in KEYS))


if __name__ == '__main__':
    main()
