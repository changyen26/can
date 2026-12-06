import os
import sys

import pytest

# 測試用記憶體資料庫，必須在 import app 之前設定
os.environ['DATABASE_URL'] = 'sqlite://'
os.environ.pop('API_KEY', None)
os.environ.pop('ENABLE_DEV_ENDPOINTS', None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
from models import db  # noqa: E402

TEST_KEY = 'test-key-123'


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module, 'API_KEY', TEST_KEY)
    monkeypatch.setattr(app_module, 'ENABLE_DEV_ENDPOINTS', False)
    app_module.app.config['TESTING'] = True
    with app_module.app.app_context():
        db.drop_all()
        db.create_all()
    with app_module.app.test_client() as c:
        yield c


@pytest.fixture
def auth():
    return {'x-api-key': TEST_KEY}
