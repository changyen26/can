import os
import hmac
import json
import time
import logging
import random
import threading
from queue import Queue, Empty, Full
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify, Response
from flask_cors import CORS
from functools import wraps
from models import db, DeviceData

# 台灣時區 (UTC+8)
TAIWAN_TZ = timezone(timedelta(hours=8))

def now_utc():
    """獲取當前 UTC 時間（不帶時區，用於資料庫儲存）"""
    return datetime.utcnow()

def from_timestamp_utc(ts_ms):
    """從毫秒時間戳轉換為 UTC datetime（不帶時區）"""
    return datetime.utcfromtimestamp(ts_ms / 1000.0)

def to_taiwan_time(dt):
    """將 datetime 轉換為台灣時區顯示"""
    if dt is None:
        return None
    # 假設資料庫中的 datetime 是 UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TAIWAN_TZ)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# Configuration
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///windmill.db')
# Fix for PostgreSQL URL format
if app.config['SQLALCHEMY_DATABASE_URI'].startswith('postgres://'):
    app.config['SQLALCHEMY_DATABASE_URI'] = app.config['SQLALCHEMY_DATABASE_URI'].replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# 上傳用金鑰：沒設定就不收資料（不再有預設值，避免金鑰等於公開）
API_KEY = os.getenv('API_KEY', '')
# 開發用端點（產生模擬資料、清空資料）預設關閉，本機測試才設 ENABLE_DEV_ENDPOINTS=1
ENABLE_DEV_ENDPOINTS = os.getenv('ENABLE_DEV_ENDPOINTS', '') == '1'
# 單次查歷史資料的上限
MAX_HISTORY_LIMIT = 5000
# 可查詢的感測欄位（白名單）
METRIC_FIELDS = (
    'voltage_v', 'current_a', 'power_w', 'rpm', 'pressure_hpa', 'temp_c',
    'humidity_pct', 'wind_mps', 'wind_voltage_v', 'solar_voltage_v',
)
# CORS origins - allow all if not specified
cors_env = os.getenv('CORS_ORIGINS', '*')
CORS_ORIGINS = cors_env.split(',') if cors_env != '*' else '*'
OFFLINE_THRESHOLD_SECONDS = int(os.getenv('OFFLINE_THRESHOLD_SECONDS', '300'))

logger.info(f"Starting Windmill Monitor API")
logger.info(f"Database: {app.config['SQLALCHEMY_DATABASE_URI'].split('://')[0]}")
if not API_KEY:
    logger.warning("API_KEY 未設定：/api/v1/ingest 會拒絕所有上傳")
logger.info(f"API Key: {API_KEY}")
logger.info(f"CORS Origins: {CORS_ORIGINS}")

# Initialize database
db.init_app(app)

# CORS configuration - Allow all origins and methods
CORS(app,
     origins="*",
     methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
     allow_headers=["Content-Type", "x-api-key"],
     expose_headers=["Content-Type"],
     supports_credentials=False,
     max_age=3600)

# Create tables on startup
with app.app_context():
    db.create_all()
    logger.info("Database tables created/verified")

# SSE clients management
sse_clients = {}
clients_lock = threading.Lock()


def require_api_key(f):
    """Decorator to protect endpoints with API key"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not API_KEY:
            return jsonify({'error': 'Server API key not configured'}), 503
        provided_key = request.headers.get('x-api-key') or ''
        # 用固定時間比對，避免從回應時間猜出金鑰
        if not hmac.compare_digest(provided_key.encode(), API_KEY.encode()):
            return jsonify({'error': 'Invalid or missing API key'}), 401
        return f(*args, **kwargs)
    return decorated_function


def broadcast_to_device_clients(device_id, data):
    """Send data to all SSE clients subscribed to a device"""
    with clients_lock:
        if device_id in sse_clients:
            for client_queue in sse_clients[device_id]:
                try:
                    client_queue.put_nowait(data)
                except Full:
                    pass



@app.route('/')
def index():
    return jsonify({'status': 'ok', 'service': 'windmill-monitor-api'})


@app.route('/api/v1/ingest', methods=['POST'])
@require_api_key
def ingest():
    """Receive and store device data"""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'error': 'Request body must be a JSON object'}), 400
        logger.info(f"📥 Received ingest request: device_id={data.get('device_id')}, ts={data.get('ts')}")

        # Validate required fields
        required_fields = ['device_id', 'ts']
        for field in required_fields:
            if field not in data:
                logger.warning(f"❌ Missing required field: {field}")
                return jsonify({'error': f'Missing required field: {field}'}), 400

        device_id = data['device_id']
        if not isinstance(device_id, str) or not device_id.strip() or len(device_id) > 100:
            return jsonify({'error': "Invalid 'device_id': must be a non-empty string up to 100 characters"}), 400
        try:
            ts_ms = int(data['ts'])
            timestamp = from_timestamp_utc(ts_ms)
        except (ValueError, TypeError, OverflowError, OSError):
            return jsonify({'error': "Invalid 'ts': must be a Unix timestamp in milliseconds"}), 400

        # Helper function to safely convert to float
        def safe_float(value, field_name):
            if value is None:
                return None
            try:
                return float(value)
            except (ValueError, TypeError):
                raise ValueError(f"Invalid type for field '{field_name}': cannot convert to float")

        # Extract and validate optional float fields
        try:
            voltage = safe_float(data.get('voltage_v'), 'voltage_v')
            current = safe_float(data.get('current_a'), 'current_a')
            pressure_hpa = safe_float(data.get('pressure_hpa'), 'pressure_hpa')
            temp_c = safe_float(data.get('temp_c'), 'temp_c')
            humidity_pct = safe_float(data.get('humidity_pct'), 'humidity_pct')
            wind_mps = safe_float(data.get('wind_mps'), 'wind_mps')
            wind_voltage_v = safe_float(data.get('wind_voltage_v'), 'wind_voltage_v')
            solar_voltage_v = safe_float(data.get('solar_voltage_v'), 'solar_voltage_v')
        except ValueError as e:
            logger.warning(f"❌ Type validation error: {str(e)}")
            return jsonify({'error': str(e)}), 400

        # Extract rpm (integer field)
        rpm = data.get('rpm')
        if rpm is not None:
            try:
                rpm = int(rpm)
            except (ValueError, TypeError):
                logger.warning(f"❌ Invalid type for field 'rpm': cannot convert to int")
                return jsonify({'error': "Invalid type for field 'rpm': cannot convert to int"}), 400

        # Calculate power: P = V × I
        power = None
        if voltage is not None and current is not None:
            power = voltage * current
            logger.info(f"⚡ Calculated power: {power:.2f}W (V={voltage}V, I={current}A)")

        # Create device data entry
        device_data = DeviceData(
            device_id=device_id,
            timestamp=timestamp,  # Store as UTC
            voltage_v=voltage,
            current_a=current,
            power_w=power,
            rpm=rpm,
            pressure_hpa=pressure_hpa,
            temp_c=temp_c,
            humidity_pct=humidity_pct,
            wind_mps=wind_mps,
            wind_voltage_v=wind_voltage_v,
            solar_voltage_v=solar_voltage_v
        )

        db.session.add(device_data)
        db.session.commit()

        logger.info(f"✅ Data saved to DB: id={device_data.id}, device_id={device_data.device_id}")

        # Broadcast to SSE clients
        broadcast_data = {
            'device_id': device_data.device_id,
            'timestamp': to_taiwan_time(device_data.timestamp).isoformat(),
            'voltage_v': device_data.voltage_v,
            'current_a': device_data.current_a,
            'power_w': device_data.power_w,
            'rpm': device_data.rpm,
            'pressure_hpa': device_data.pressure_hpa,
            'temp_c': device_data.temp_c,
            'humidity_pct': device_data.humidity_pct,
            'wind_mps': device_data.wind_mps,
            'wind_voltage_v': device_data.wind_voltage_v,
            'solar_voltage_v': device_data.solar_voltage_v
        }
        broadcast_to_device_clients(device_data.device_id, broadcast_data)
        logger.info(f"📡 Broadcast to SSE clients: device_id={device_data.device_id}")

        return jsonify({
            'status': 'success',
            'id': device_data.id,
            'device_id': device_data.device_id
        }), 201

    except Exception as e:
        logger.exception("❌ Error in ingest")
        db.session.rollback()
        return jsonify({'error': 'Internal server error'}), 500


@app.route('/api/v1/stream')
def stream():
    """SSE endpoint for real-time data"""
    device_id = request.args.get('device_id')
    if not device_id:
        return jsonify({'error': 'device_id parameter required'}), 400

    logger.info(f"🔌 SSE connection opened: device_id={device_id}")

    def event_stream():
        client_queue = Queue(maxsize=10)

        with clients_lock:
            if device_id not in sse_clients:
                sse_clients[device_id] = []
            sse_clients[device_id].append(client_queue)

        try:
            # Send initial connection message
            yield f"data: {json.dumps({'type': 'connected', 'device_id': device_id})}\n\n"

            while True:
                try:
                    data = client_queue.get(timeout=15)  # 15 second timeout
                    yield f"data: {json.dumps(data)}\n\n"
                except Empty:
                    # Send keepalive every 15 seconds to keep connection alive
                    yield f": keepalive {to_taiwan_time(now_utc()).isoformat()}\n\n"
        finally:
            logger.info(f"🔌 SSE connection closed: device_id={device_id}")
            with clients_lock:
                if device_id in sse_clients:
                    sse_clients[device_id].remove(client_queue)
                    if not sse_clients[device_id]:
                        del sse_clients[device_id]

    response = Response(event_stream(), mimetype='text/event-stream')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['Connection'] = 'keep-alive'
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response


@app.route('/api/v1/devices')
def get_devices():
    """Get list of all devices that have sent data"""
    try:
        devices = db.session.query(DeviceData.device_id).distinct().all()
        device_list = []

        logger.info(f"📋 Getting devices list: found {len(devices)} unique device(s)")

        for (device_id,) in devices:
            # Get latest data for each device
            latest = DeviceData.query.filter_by(device_id=device_id)\
                .order_by(DeviceData.timestamp.desc()).first()

            if latest:
                timestamp_tz = to_taiwan_time(latest.timestamp)
                offline = (to_taiwan_time(now_utc()) - timestamp_tz).total_seconds() > OFFLINE_THRESHOLD_SECONDS
                device_list.append({
                    'device_id': device_id,
                    'last_seen': timestamp_tz.isoformat(),
                    'offline': offline
                })

        logger.info(f"✅ Returning {len(device_list)} device(s)")
        return jsonify({'devices': device_list})
    except Exception as e:
        logger.exception("❌ Error getting devices")
        return jsonify({'error': 'Internal server error'}), 500


@app.route('/api/v1/latest')
def get_latest():
    """Get latest data for a device"""
    device_id = request.args.get('device_id')
    if not device_id:
        return jsonify({'error': 'device_id parameter required'}), 400

    try:
        latest = DeviceData.query.filter_by(device_id=device_id)\
            .order_by(DeviceData.timestamp.desc()).first()

        if not latest:
            return jsonify({'error': 'No data found for device'}), 404

        timestamp_tz = to_taiwan_time(latest.timestamp)
        offline = (to_taiwan_time(now_utc()) - timestamp_tz).total_seconds() > OFFLINE_THRESHOLD_SECONDS

        return jsonify({
            'device_id': latest.device_id,
            'timestamp': timestamp_tz.isoformat(),
            'offline': offline,
            'data': {
                'voltage_v': latest.voltage_v,
                'current_a': latest.current_a,
                'power_w': latest.power_w,
                'rpm': latest.rpm,
                'pressure_hpa': latest.pressure_hpa,
                'temp_c': latest.temp_c,
                'humidity_pct': latest.humidity_pct,
                'wind_mps': latest.wind_mps,
                'wind_voltage_v': latest.wind_voltage_v,
                'solar_voltage_v': latest.solar_voltage_v
            }
        })
    except Exception:
        logger.exception("❌ Error handling request")
        return jsonify({'error': 'Internal server error'}), 500


@app.route('/api/v1/history')
def get_history():
    """Get historical data for a device"""
    device_id = request.args.get('device_id')
    metric = request.args.get('metric')
    from_ts = request.args.get('from')
    to_ts = request.args.get('to')
    limit = request.args.get('limit', 1000, type=int)

    if not device_id:
        return jsonify({'error': 'device_id parameter required'}), 400
    if metric and metric not in METRIC_FIELDS:
        return jsonify({'error': f"Unknown metric '{metric}'"}), 400
    limit = max(1, min(limit or 1000, MAX_HISTORY_LIMIT))

    try:
        query = DeviceData.query.filter_by(device_id=device_id)

        if from_ts:
            from_dt = from_timestamp_utc(int(from_ts))  # Convert to UTC for DB query
            query = query.filter(DeviceData.timestamp >= from_dt)

        if to_ts:
            to_dt = from_timestamp_utc(int(to_ts))  # Convert to UTC for DB query
            query = query.filter(DeviceData.timestamp <= to_dt)

        results = query.order_by(DeviceData.timestamp.desc()).limit(limit).all()

        history = []
        for record in reversed(results):
            timestamp_tz = to_taiwan_time(record.timestamp)
            entry = {
                'timestamp': timestamp_tz.isoformat(),
                'ts': int(timestamp_tz.timestamp() * 1000)
            }

            if metric:
                # Return only requested metric
                entry[metric] = getattr(record, metric, None)
            else:
                # Return all metrics
                entry.update({
                    'voltage_v': record.voltage_v,
                    'current_a': record.current_a,
                    'power_w': record.power_w,
                    'rpm': record.rpm,
                    'pressure_hpa': record.pressure_hpa,
                    'temp_c': record.temp_c,
                    'humidity_pct': record.humidity_pct,
                    'wind_mps': record.wind_mps,
                    'wind_voltage_v': record.wind_voltage_v,
                    'solar_voltage_v': record.solar_voltage_v
                })

            history.append(entry)

        return jsonify({
            'device_id': device_id,
            'count': len(history),
            'history': history
        })
    except Exception:
        logger.exception("❌ Error handling request")
        return jsonify({'error': 'Internal server error'}), 500


@app.route('/api/v1/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy', 'timestamp': to_taiwan_time(now_utc()).isoformat()})


# Development endpoints
@app.route('/api/v1/dev/simulate', methods=['POST'])
@require_api_key
def simulate_data():
    """Development only: Simulate device data"""
    if not ENABLE_DEV_ENDPOINTS:
        return jsonify({'error': 'Not found'}), 404
    try:
        body = request.get_json(silent=True) or {}
        count = max(1, min(int(body.get('count', 20)), 1000))
        device_id = str(body.get('device_id', 'esp32-001'))[:100]

        logger.info(f"🧪 Simulating {count} data points for device {device_id}")

        now = now_utc()  # Use UTC for database storage
        created = []

        for i in range(count):
            timestamp = now - timedelta(minutes=count - i)

            # Generate sensor data
            voltage = round(12 + random.uniform(-1, 1), 2)
            current = round(1.2 + random.uniform(-0.2, 0.3), 2)
            power = voltage * current  # Calculate power
            wind_voltage = round(5 + random.uniform(-0.5, 0.5), 2)
            solar_voltage = round(18 + random.uniform(-1, 1), 2)

            device_data = DeviceData(
                device_id=device_id,
                timestamp=timestamp,
                voltage_v=voltage,
                current_a=current,
                power_w=power,
                rpm=int(3400 + random.uniform(-200, 300)),
                pressure_hpa=round(1013 + random.uniform(-5, 5), 2),
                temp_c=round(25 + random.uniform(-3, 3), 1),
                humidity_pct=round(55 + random.uniform(-10, 10), 1),
                wind_mps=round(3.5 + random.uniform(-1, 1.5), 1),
                wind_voltage_v=wind_voltage,
                solar_voltage_v=solar_voltage
            )

            db.session.add(device_data)
            created.append(device_data.id)

        db.session.commit()
        logger.info(f"✅ Simulated {count} data points")

        return jsonify({
            'status': 'success',
            'device_id': device_id,
            'count': count,
            'message': f'Created {count} simulated data points'
        }), 201

    except Exception as e:
        logger.exception("❌ Error simulating data")
        db.session.rollback()
        return jsonify({'error': 'Internal server error'}), 500


@app.route('/api/v1/dev/clear', methods=['POST'])
@require_api_key
def clear_data():
    """Development only: Clear all device data"""
    if not ENABLE_DEV_ENDPOINTS:
        return jsonify({'error': 'Not found'}), 404
    try:
        count = db.session.query(DeviceData).count()
        db.session.query(DeviceData).delete()
        db.session.commit()

        logger.info(f"🗑️ Cleared {count} data points")

        return jsonify({
            'status': 'success',
            'deleted': count,
            'message': f'Cleared {count} data points'
        })

    except Exception as e:
        logger.exception("❌ Error clearing data")
        db.session.rollback()
        return jsonify({'error': 'Internal server error'}), 500


if __name__ == '__main__':
    port = int(os.getenv('PORT', '5000'))
    logger.info(f"🚀 Starting Flask server on port {port}")
    app.run(host='0.0.0.0', port=port, debug=os.getenv('FLASK_ENV') == 'development')
