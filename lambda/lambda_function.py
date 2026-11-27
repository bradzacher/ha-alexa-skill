"""
Copyright 2019 Jason Hu <awaregit at gmail.com>
Modified 2020 Matthew Hilton <matthilton2005@gmail.com>
Refactor and Modernised 2025 Matthew Hilton <matthilton2005@gmail.com>

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import json
import logging
import logging.handlers
import os
from typing import Any

import urllib3
import urllib3.exceptions

# Configure debug mode
_debug = bool(os.environ.get('DEBUG'))

# Configure logging with enhanced formatting
_log_format = '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
_formatter = logging.Formatter(_log_format)

# Console handler
_console_handler = logging.StreamHandler()
_console_handler.setFormatter(_formatter)

# Logger setup
_logger = logging.getLogger('HomeAssistant-SmartHome')
_logger.setLevel(logging.DEBUG if _debug else logging.INFO)
_logger.addHandler(_console_handler)

# Suppress debug logs from urllib3
logging.getLogger('urllib3').setLevel(logging.INFO)

# Reuse one PoolManager (and its TLS session) across warm invocations.
# SSL verification stays on unless NOT_VERIFY_SSL is set. retries=False so
# we only retry ourselves, and only on pre-response connection failures.
_verify_ssl = not bool(os.environ.get('NOT_VERIFY_SSL'))
_http = urllib3.PoolManager(
    cert_reqs='CERT_REQUIRED' if _verify_ssl else 'CERT_NONE',
    timeout=urllib3.Timeout(connect=2.0, read=10.0),
    retries=False,
)


def _is_retryable_connection_error(exc: BaseException) -> bool:
    """True if the request may not have reached HA (safe to retry once).

    Retry stale keep-alive closes and connect/handshake failures. Do not retry
    read timeouts or any case where an HTTP response was received — those
    can mean HA already accepted a non-idempotent directive.
    """
    if isinstance(exc, urllib3.exceptions.ReadTimeoutError):
        return False
    if isinstance(exc, urllib3.exceptions.ProtocolError):
        return True
    if isinstance(exc, urllib3.exceptions.ConnectTimeoutError):
        # Includes NewConnectionError in urllib3
        return True
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return True
    return False


def _http_request(method: str, url: str, **kwargs: Any):
    """Single HTTP request, with one retry on a stale or unopened connection."""
    try:
        return _http.request(method, url, **kwargs)
    except Exception as exc:
        if not _is_retryable_connection_error(exc):
            raise
        _logger.info(
            'Retrying %s after connection error before a response: %s',
            method,
            type(exc).__name__,
        )
        return _http.request(method, url, **kwargs)


def _is_warmup_event(event: Any) -> bool:
    return isinstance(event, dict) and event.get('warmup') is True


def _handle_warmup() -> dict[str, Any]:
    """Cheap unauthenticated GET to keep the TLS session to HA alive.

    GET /manifest.json is a public frontend asset and returns 200 without a
    token. Do not use /api/ here: Home Assistant logs an unauthenticated
    call as invalid authentication. No HA token is used or stored.
    """
    base_url = os.environ.get('BASE_URL')
    if base_url is None:
        _logger.error('BASE_URL environment variable not set')
        raise ValueError('BASE_URL environment variable must be set')
    base_url = base_url.rstrip('/')
    try:
        response = _http_request('GET', f'{base_url}/manifest.json')
        ok = response.status == 200
        _logger.info('Warmup request completed with status %s', response.status)
        return {'warmup': True, 'ok': ok, 'status': response.status}
    except Exception as exc:
        _logger.exception('Warmup request failed: %s', type(exc).__name__)
        return {'warmup': True, 'ok': False, 'error': type(exc).__name__}


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Handle incoming Alexa directive.
    
    Args:
        event: The Alexa directive event payload
        context: AWS Lambda context object
        
    Returns:
        Response payload for Alexa
        
    Raises:
        AssertionError: If request validation fails
    """

    if _is_warmup_event(event):
        _logger.info('Processing warmup request')
        return _handle_warmup()
    
    _logger.info('Processing Alexa request')
    _logger.debug('Event payload: %s', json.dumps(event, indent=2))

    try:
        base_url = os.environ.get('BASE_URL')
        if base_url is None:
            _logger.error('BASE_URL environment variable not set')
            raise ValueError('BASE_URL environment variable must be set')
        base_url = base_url.rstrip('/')
        _logger.debug('Base URL: %s', base_url)

        directive = event.get('directive')
        if directive is None:
            _logger.error('Malformed request: missing directive')
            raise ValueError('Request missing required directive field')
            
        payload_version = directive.get('header', {}).get('payloadVersion')
        if payload_version != '3':
            _logger.error('Unsupported payloadVersion: %s', payload_version)
            raise ValueError(f'Only payloadVersion 3 is supported, got {payload_version}')
        
        scope = directive.get('endpoint', {}).get('scope')
        if scope is None:
            # token is in grantee for Linking directive 
            scope = directive.get('payload', {}).get('grantee')
        if scope is None:
            # token is in payload for Discovery directive 
            scope = directive.get('payload', {}).get('scope')
            
        if scope is None:
            _logger.error('Malformed request: missing scope/token')
            raise ValueError('Request missing scope in endpoint or payload')
            
        scope_type = scope.get('type')
        if scope_type != 'BearerToken':
            _logger.error('Unsupported scope type: %s', scope_type)
            raise ValueError(f'Only BearerToken scope is supported, got {scope_type}')

        token = scope.get('token')
        if token is None and _debug:
            _logger.debug('Token not found in request, using LONG_LIVED_ACCESS_TOKEN from environment')
            token = os.environ.get('LONG_LIVED_ACCESS_TOKEN')
        
        if token is None:
            _logger.error('No authentication token available')
            raise ValueError('Authentication token is required')
        
        verify_ssl = not bool(os.environ.get('NOT_VERIFY_SSL'))
        _logger.debug('SSL verification enabled: %s', verify_ssl)
        
        _logger.info('Sending request to Home Assistant')
        response = _http_request(
            'POST', 
            f'{base_url}/api/alexa/smart_home',
            headers={
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json',
            },
            body=json.dumps(event).encode('utf-8'),
        )
        
        _logger.debug('Response status: %s', response.status)
        
        if response.status >= 400:
            response_text = response.data.decode('utf-8')
            _logger.error('Home Assistant returned error %s: %s', response.status, response_text)
            
            error_type = 'INVALID_AUTHORIZATION_CREDENTIAL' if response.status in (401, 403) else 'INTERNAL_ERROR'
            return {
                'event': {
                    'payload': {
                        'type': error_type,
                        'message': response_text,
                    }
                }
            }
        
        response_data = json.loads(response.data.decode('utf-8'))
        _logger.info('Successfully processed Alexa request')
        _logger.debug('Response: %s', json.dumps(response_data, indent=2))
        return response_data
        
    except (ValueError, KeyError, json.JSONDecodeError) as e:
        _logger.exception('Error processing request: %s', str(e))
        return {
            'event': {
                'payload': {
                    'type': 'INVALID_REQUEST',
                    'message': str(e),
                }
            }
        }
    except Exception as e:
        _logger.exception('Unexpected error: %s', str(e))
        return {
            'event': {
                'payload': {
                    'type': 'INTERNAL_ERROR',
                    'message': 'An unexpected error occurred',
                }
            }
        }
