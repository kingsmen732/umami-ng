import os
import re
from datetime import datetime
from dateutil.parser import parse as date_parse
from dotenv import load_dotenv
from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from supabase import create_client, Client
from user_agents import parse

load_dotenv()

app = Flask(__name__, template_folder='templates')

# CORS Configuration - Restrict to allowed origins
allowed_origins = os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
allowed_origins = [origin.strip() for origin in allowed_origins if origin.strip()]
CORS(app, origins=allowed_origins, allow_headers=["Content-Type", "Authorization"], methods=["GET", "POST", "OPTIONS"])

# Rate Limiting Configuration
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200000 per day", "50000 per hour"],
    storage_uri="memory://",
)

supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_KEY")
supabase: Client = create_client(supabase_url, supabase_key)

# Determine if running in production
is_production = os.environ.get("FLASK_ENV") == "production"


def get_country_code(country_name):
    """Get ISO country code from country name."""
    import pycountry
    if not country_name or country_name.lower() == 'unknown':
        return None
    try:
        country = pycountry.countries.get(name=country_name)
        if country:
            return country.alpha_2
        fuzzy = pycountry.countries.search_fuzzy(country_name)
        if fuzzy:
            return fuzzy[0].alpha_2
    except Exception:
        return None
    return None


def require_auth(f):
    """Decorator to require internal API secret and domain validation."""
    from functools import wraps
    
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # 1. Check Internal Secret
        internal_secret = os.environ.get("INTERNAL_API_SECRET")
        if not internal_secret:
            # If secret is not set in env, fail secure
            app.logger.error("INTERNAL_API_SECRET not set in environment")
            return jsonify({"error": "Server configuration error"}), 500
            
        request_secret = request.headers.get("X-Internal-Secret")
        if request_secret != internal_secret:
            return jsonify({"error": "Unauthorized"}), 401

        # 2. Check Domain
        allowed_domains = os.environ.get("ALLOWED_DOMAINS", "").split(",")
        allowed_domains = [d.strip() for d in allowed_domains if d.strip()]
        
        # If no domains are configured, technically anyone with the secret could access matched by the frontend
        # But for defense in depth, we expect an X-User-Email
        user_email = request.headers.get("X-User-Email")
        if not user_email:
             return jsonify({"error": "Missing user context"}), 400
             
        # Simple domain extraction
        try:
            domain = user_email.split("@")[1]
        except IndexError:
             return jsonify({"error": "Invalid email format"}), 400
             
        if allowed_domains and domain not in allowed_domains:
            # Domain mismatch
            return jsonify({"error": "Access denied for this domain"}), 403

        return f(*args, **kwargs)
    return decorated_function


def sanitize_string(value, max_length=500):
    """Sanitize string input to prevent injection attacks."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    # Remove potential script tags and dangerous characters
    value = re.sub(r'<[^>]*>', '', value)
    # Limit length
    return value[:max_length].strip() if value else None


def validate_session_id(session_id):
    """Validate session ID format."""
    if not session_id or not isinstance(session_id, str):
        return False
    # Session IDs should be alphanumeric with dashes/underscores, max 128 chars
    if len(session_id) > 128:
        return False
    if not re.match(r'^[a-zA-Z0-9_-]+$', session_id):
        return False
    return True


@app.after_request
def add_security_headers(response):
    """Add security headers to all responses."""
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
    # Remove server header to hide Flask version
    response.headers.pop('Server', None)
    return response


@app.errorhandler(429)
def ratelimit_handler(e):
    """Handle rate limit exceeded."""
    return jsonify({"error": "Rate limit exceeded. Please try again later."}), 429


@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')


@app.route('/api/analytics', methods=['GET', 'OPTIONS'])
@limiter.limit("100 per minute")
@require_auth
def get_analytics():
    if request.method == 'OPTIONS':
        return '', 200

    try:
        # Sanitize all filter parameters
        params = {
            'country_filter': sanitize_string(request.args.get('country_filter'), 100),
            'start_date_filter': request.args.get('start_date_filter'),
            'end_date_filter': request.args.get('end_date_filter'),
            'visitor_type_filter': sanitize_string(request.args.get('visitor_type_filter'), 50),
            'device_filter': sanitize_string(request.args.get('device_filter'), 50),
            'url_filter': sanitize_string(request.args.get('url_filter'), 500),
            'browser_filter': sanitize_string(request.args.get('browser_filter'), 100),
            'ip_filter': sanitize_string(request.args.get('ip_filter'), 50),
            'isp_filter': sanitize_string(request.args.get('isp_filter'), 200),
        }

        # Convert empty strings to None and parse dates to ISO8601 strings
        for k, v in params.items():
            if not v:
                params[k] = None
            else:
                if k in ('start_date_filter', 'end_date_filter') and v is not None:
                    try:
                        dt = date_parse(v)
                        params[k] = dt.isoformat()
                    except Exception:
                        params[k] = None

        response = supabase.rpc('get_filtered_analytics_visual', params).execute()
        data = response.data or {}

        if 'stats' in data:
            stats = data['stats']
            total = stats.get('total_visitors', 0)
            unique = stats.get('unique_visitors', 0)
            stats['repeated_visitors'] = max(0, total - unique)
            data['stats'] = stats

        return jsonify(data)

    except Exception as e:
        app.logger.error(f"Error in /api/analytics: {e}", exc_info=True)
        # Don't expose internal error details in production
        error_msg = "An error occurred processing your request." if is_production else str(e)
        return jsonify({"error": error_msg}), 500


@app.route('/track', methods=['POST', 'OPTIONS'])
@limiter.limit("100 per minute")
def track():
    if request.method == 'OPTIONS':
        return '', 200

    try:
        data = request.get_json(force=True)
        session_id = data.get("sessionId")
        
        # Validate session ID
        if not validate_session_id(session_id):
            return jsonify({"error": "Invalid sessionId format"}), 400

        def norm(val):
            return None if not val or str(val).lower() == 'unknown' else sanitize_string(val)

        ua_string = sanitize_string(data.get("userAgent", ""), 500)
        ua = parse(ua_string) if ua_string else None

        if ua:
            if ua.is_mobile:
                device_type = "Mobile"
            elif ua.is_tablet:
                device_type = "Tablet"
            else:
                device_type = "Desktop"
        else:
            device_type = "Unknown"

        country = norm(data.get("country"))
        city = norm(data.get("city"))
        isp = norm(data.get("isp"))
        public_ip = norm(data.get("publicIp"))
        country_code = sanitize_string(data.get("countryCode"), 5) or get_country_code(country)

        # Parse timestamp safely: convert milliseconds timestamp to ISO8601 string if it looks like milliseconds
        first_seen_raw = data.get("timestamp")
        first_seen = None
        if first_seen_raw is not None:
            try:
                # If numeric and very large, treat as milliseconds
                if isinstance(first_seen_raw, (int, float)) or (isinstance(first_seen_raw, str) and first_seen_raw.isdigit()):
                    ts = int(first_seen_raw)
                    # If ts looks like ms timestamp, convert to seconds
                    if ts > 10**12:  # Likely microseconds, too large, divide
                        ts = ts // 1000
                    if ts > 10**10:  # Too large, divide by 1000 more
                        ts = ts // 1000
                    first_seen = datetime.utcfromtimestamp(ts / 1000 if ts > 10**9 else ts).isoformat()
                else:
                    # Try parsing ISO string
                    first_seen = date_parse(str(first_seen_raw)).isoformat()
            except Exception:
                first_seen = None

        visitor_record = {
            "session_id": session_id,
            "public_ip": public_ip,
            "country": country,
            "country_code": country_code,
            "city": city,
            "isp": isp,
            "page_visited": sanitize_string(data.get("pageVisited"), 1000),
            "user_agent": ua_string,
            "device_type": device_type,
            "browser": ua.browser.family if ua else None,
            "operating_system": ua.os.family if ua else None,
            "first_seen": first_seen,
            "time_spent_seconds": None,
        }

        if data.get("timeSpentSeconds") is not None:
            try:
                ts = int(data.get("timeSpentSeconds") or 0)
                ts = max(0, min(ts, 86400))
                visitor_record["time_spent_seconds"] = ts
            except (ValueError, TypeError):
                pass

        # Remove keys with None to avoid sending null values
        visitor_record = {k: v for k, v in visitor_record.items() if v is not None}

        supabase.table('visitors') \
            .upsert(visitor_record, on_conflict='session_id') \
            .execute()

        return jsonify({"success": True}), 201

    except Exception as e:
        app.logger.error(f"Error in /track: {e}", exc_info=True)
        error_msg = "An error occurred processing your request." if is_production else str(e)
        return jsonify({"error": error_msg}), 500


@app.route('/log/time', methods=['POST', 'OPTIONS'])
@limiter.limit("200 per minute")
@require_auth
def log_time():
    if request.method == 'OPTIONS':
        return '', 200

    try:
        data = request.get_json(force=True)
        session_id = data.get("sessionId")
        
        # Validate session ID
        if not validate_session_id(session_id):
            return jsonify({"error": "Invalid sessionId format"}), 400

        time_spent_seconds = data.get("timeSpentSeconds", 0)
        if time_spent_seconds is not None:
            try:
                time_spent_seconds = max(0, min(int(time_spent_seconds), 86400))
            except (ValueError, TypeError):
                time_spent_seconds = 0

        # Update the visitor record with time spent
        update_data = {
            "time_spent_seconds": time_spent_seconds
        }

        supabase.table('visitors') \
            .update(update_data) \
            .eq('session_id', session_id) \
            .execute()

        return jsonify({"success": True, "time_logged": time_spent_seconds}), 200

    except Exception as e:
        app.logger.error(f"Error in /log/time: {e}", exc_info=True)
        error_msg = "An error occurred processing your request." if is_production else str(e)
        return jsonify({"error": error_msg}), 500


if __name__ == '__main__':
    # Disable debug mode in production
    debug_mode = not is_production
    app.run(debug=debug_mode, host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))