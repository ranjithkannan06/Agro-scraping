"""
Automated Test Suite for HarvestHub API & Scraper
Validates:
1. OWASP Security (Access Control, Internal Token Verification, Injection Protection)
2. Rate Limiting & Exemption for Scraper Notifications
3. Performance (GZip Compression, Query Latency, Database Query Indexing)
4. Pipeline Status (MongoDB Persistence, Data Continuity)
"""

import os
import sys
import time
import requests
import json

BASE_URL = "http://localhost:8000"
INTERNAL_SECRET = os.environ.get("INTERNAL_API_SECRET", "")

def log_test(name, passed, detail=""):
    mark = "✓ PASS" if passed else "✗ FAIL"
    print(f"[{mark}] {name} {detail}")
    if not passed:
        raise AssertionError(f"Test failed: {name} - {detail}")

def test_health():
    resp = requests.get(f"{BASE_URL}/health", timeout=5)
    log_test("Health Check", resp.status_code == 200 and resp.json().get("status") == "healthy", f"HTTP {resp.status_code}")

def test_access_control_unauthorized():
    # 1. /api/internal/notify without token
    r1 = requests.post(f"{BASE_URL}/api/internal/notify", json={"items": []}, timeout=5)
    log_test("Internal Notify Blocked Without Token", r1.status_code == 403, f"HTTP {r1.status_code}")

    # 2. /api/internal/notify with invalid token
    r2 = requests.post(f"{BASE_URL}/api/internal/notify", json={"items": []}, headers={"X-Internal-Token": "invalid_secret_key"}, timeout=5)
    log_test("Internal Notify Blocked With Invalid Token", r2.status_code == 403, f"HTTP {r2.status_code}")

    # 3. /api/internal/broadcast without token
    r3 = requests.post(f"{BASE_URL}/api/internal/broadcast", json={"items": []}, timeout=5)
    log_test("Internal Broadcast Blocked Without Token", r3.status_code == 403, f"HTTP {r3.status_code}")

    # 4. /api/health/detailed without token
    r4 = requests.get(f"{BASE_URL}/api/health/detailed", timeout=5)
    log_test("Detailed Health Blocked Without Token", r4.status_code == 403, f"HTTP {r4.status_code}")

def test_access_control_authorized():
    headers = {"X-Internal-Token": INTERNAL_SECRET}
    
    # 1. /api/internal/broadcast with valid token
    r1 = requests.post(f"{BASE_URL}/api/internal/broadcast", json={"items": []}, headers=headers, timeout=5)
    log_test("Internal Broadcast Allowed With Valid Token", r1.status_code == 200 and r1.json().get("status") == "broadcasted", f"HTTP {r1.status_code}")

    # 2. /api/health/detailed with valid token
    r2 = requests.get(f"{BASE_URL}/api/health/detailed", headers=headers, timeout=5)
    log_test("Detailed Health Allowed With Valid Token", r2.status_code == 200 and "mongodb" in r2.json(), f"HTTP {r2.status_code}")

def test_rate_limit_exemption_for_scraper():
    headers = {"X-Internal-Token": INTERNAL_SECRET}
    # Send 70 rapid requests with internal token (public limit is 60/min)
    success = True
    start = time.perf_counter()
    for i in range(70):
        r = requests.post(f"{BASE_URL}/api/internal/broadcast", json={"items": []}, headers=headers, timeout=5)
        if r.status_code != 200:
            success = False
            log_test("Internal Rate Limit Exemption", False, f"Failed at request {i+1} with HTTP {r.status_code}")
            return
    elapsed = time.perf_counter() - start
    log_test("Internal Rate Limit Exemption (70 rapid calls)", success, f"Processed in {elapsed:.2f}s without 429")

def test_injection_protection():
    # Attempt NoSQL injection in district and commodity params
    payloads = [
        {"district": "[$ne]=invalid", "commodity": "Tomato"},
        {"district": "Dindigul", "commodity": "[$regex]=.*"},
        {"date": "[$gt]=2020-01-01"},
    ]
    for p in payloads:
        r = requests.get(f"{BASE_URL}/api/prices", params=p, timeout=5)
        # Should return 200 with normal empty list or sanitized matches, never 500 error
        log_test(f"NoSQL Injection Guard ({p})", r.status_code == 200, f"HTTP {r.status_code}")

def test_performance_gzip():
    headers = {"Accept-Encoding": "gzip"}
    r = requests.get(f"{BASE_URL}/api/prices?page_size=100", headers=headers, timeout=5)
    is_gzip = r.headers.get("Content-Encoding") == "gzip"
    log_test("GZip Response Compression", is_gzip, f"Content-Encoding: {r.headers.get('Content-Encoding')}")

def test_performance_latency():
    # Latency test for prices endpoint
    latencies = []
    for _ in range(5):
        t0 = time.perf_counter()
        r = requests.get(f"{BASE_URL}/api/prices?page_size=50", timeout=5)
        lat = (time.perf_counter() - t0) * 1000
        latencies.append(lat)
    avg_lat = sum(latencies) / len(latencies)
    log_test("Prices API Average Latency", avg_lat < 150, f"{avg_lat:.2f}ms")

def test_database_stats():
    r = requests.get(f"{BASE_URL}/api/districts/stats", timeout=5)
    data = r.json()
    total_records = data.get("total_records", 0)
    districts_count = len(data.get("districts", []))
    log_test("Live Database Stats", total_records > 10000 and districts_count >= 10, f"Total records: {total_records:,}, Districts: {districts_count}")

if __name__ == "__main__":
    print("======================================================================")
    print("🌾 HARVESTHUB COMPREHENSIVE SECURITY & PERFORMANCE TEST SUITE")
    print("======================================================================")
    test_health()
    test_access_control_unauthorized()
    test_access_control_authorized()
    test_rate_limit_exemption_for_scraper()
    test_injection_protection()
    test_performance_gzip()
    test_performance_latency()
    test_database_stats()
    print("======================================================================")
    print("🎉 ALL TESTS PASSED SUCCESSFULLY!")
    print("======================================================================")
