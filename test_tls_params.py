#!/usr/bin/env python

import requests

# Test 1: Basic request without TLS parameters
print("Test 1: Basic request without TLS parameters")
try:
    response = requests.get('https://httpbin.org/get')
    print(f"Status code: {response.status_code}")
    print("Success: Request without TLS parameters works")
except Exception as e:
    print(f"Error: {e}")

# Test 2: Request with TLS version
print("\nTest 2: Request with TLS version")
try:
    response = requests.get('https://httpbin.org/get', tls_version='TLSv1.3')
    print(f"Status code: {response.status_code}")
    print("Success: Request with TLS version works")
except Exception as e:
    print(f"Error: {e}")

# Test 3: Request with ciphers
print("\nTest 3: Request with ciphers")
try:
    response = requests.get('https://httpbin.org/get', ciphers='DEFAULT@SECLEVEL=2')
    print(f"Status code: {response.status_code}")
    print("Success: Request with ciphers works")
except Exception as e:
    print(f"Error: {e}")

# Test 4: Request with both TLS version and ciphers
print("\nTest 4: Request with both TLS version and ciphers")
try:
    response = requests.get('https://httpbin.org/get', tls_version='TLSv1.2', ciphers='DEFAULT@SECLEVEL=1')
    print(f"Status code: {response.status_code}")
    print("Success: Request with both TLS version and ciphers works")
except Exception as e:
    print(f"Error: {e}")

# Test 5: Session with TLS parameters
print("\nTest 5: Session with TLS parameters")
try:
    session = requests.Session()
    session.tls_version = 'TLSv1.3'
    session.ciphers = 'DEFAULT@SECLEVEL=2'
    response = session.get('https://httpbin.org/get')
    print(f"Status code: {response.status_code}")
    print("Success: Session with TLS parameters works")
except Exception as e:
    print(f"Error: {e}")

# Test 6: Session with overridden TLS parameters
print("\nTest 6: Session with overridden TLS parameters")
try:
    session = requests.Session()
    session.tls_version = 'TLSv1.3'
    session.ciphers = 'DEFAULT@SECLEVEL=2'
    response = session.get('https://httpbin.org/get', tls_version='TLSv1.2', ciphers='DEFAULT@SECLEVEL=1')
    print(f"Status code: {response.status_code}")
    print("Success: Session with overridden TLS parameters works")
except Exception as e:
    print(f"Error: {e}")
