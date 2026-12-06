import time

import app as app_module


def _payload(**overrides):
    data = {
        'device_id': 'esp32-001',
        'ts': int(time.time() * 1000),
        'voltage_v': 12.5,
        'current_a': 2.0,
        'rpm': 3400,
        'wind_voltage_v': 5.1,
        'solar_voltage_v': 18.2,
    }
    data.update(overrides)
    return data


# ---------- 上傳（ingest） ----------

def test_ingest_saves_data_and_calculates_power(client, auth):
    res = client.post('/api/v1/ingest', json=_payload(), headers=auth)
    assert res.status_code == 201

    latest = client.get('/api/v1/latest?device_id=esp32-001').get_json()
    assert latest['data']['power_w'] == 25.0  # P = V × I
    assert latest['data']['solar_voltage_v'] == 18.2


def test_ingest_rejects_wrong_or_missing_key(client):
    assert client.post('/api/v1/ingest', json=_payload()).status_code == 401
    res = client.post('/api/v1/ingest', json=_payload(), headers={'x-api-key': 'wrong'})
    assert res.status_code == 401


def test_ingest_refused_when_server_key_not_configured(client, monkeypatch):
    monkeypatch.setattr(app_module, 'API_KEY', '')
    res = client.post('/api/v1/ingest', json=_payload(), headers={'x-api-key': ''})
    assert res.status_code == 503


def test_ingest_validates_body(client, auth):
    assert client.post('/api/v1/ingest', data='not json', headers=auth).status_code == 400
    assert client.post('/api/v1/ingest', json=[1, 2], headers=auth).status_code == 400
    assert client.post('/api/v1/ingest', json={'device_id': 'x'}, headers=auth).status_code == 400
    assert client.post('/api/v1/ingest', json=_payload(ts='abc'), headers=auth).status_code == 400
    assert client.post('/api/v1/ingest', json=_payload(device_id=''), headers=auth).status_code == 400
    assert client.post('/api/v1/ingest', json=_payload(voltage_v='high'), headers=auth).status_code == 400


# ---------- 查詢 ----------

def test_devices_and_online_status(client, auth):
    client.post('/api/v1/ingest', json=_payload(device_id='a'), headers=auth)
    client.post('/api/v1/ingest', json=_payload(device_id='b'), headers=auth)
    devices = client.get('/api/v1/devices').get_json()['devices']
    ids = {d['device_id'] for d in devices}
    assert ids == {'a', 'b'}
    assert not any(d['offline'] for d in devices)


def test_history_range_metric_and_limit(client, auth):
    now = int(time.time() * 1000)
    for i in range(5):
        client.post('/api/v1/ingest', json=_payload(ts=now - (5 - i) * 1000, voltage_v=10 + i), headers=auth)

    res = client.get(f'/api/v1/history?device_id=esp32-001&metric=voltage_v&limit=3')
    history = res.get_json()['history']
    assert [h['voltage_v'] for h in history] == [12.0, 13.0, 14.0]  # 最新 3 筆、時間由舊到新


def test_history_rejects_unknown_metric(client):
    res = client.get('/api/v1/history?device_id=esp32-001&metric=__class__')
    assert res.status_code == 400


def test_history_requires_device_id(client):
    assert client.get('/api/v1/history').status_code == 400


# ---------- 開發用端點 ----------

def test_dev_endpoints_hidden_by_default(client, auth):
    assert client.post('/api/v1/dev/clear', headers=auth).status_code == 404
    assert client.post('/api/v1/dev/simulate', json={}, headers=auth).status_code == 404


def test_dev_endpoints_need_key_even_when_enabled(client, auth, monkeypatch):
    monkeypatch.setattr(app_module, 'ENABLE_DEV_ENDPOINTS', True)
    assert client.post('/api/v1/dev/clear').status_code == 401

    res = client.post('/api/v1/dev/simulate', json={'count': 3}, headers=auth)
    assert res.status_code == 201
    res = client.post('/api/v1/dev/clear', headers=auth)
    assert res.get_json()['deleted'] == 3


def test_health(client):
    assert client.get('/api/v1/health').get_json()['status'] == 'healthy'
