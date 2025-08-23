#!/usr/bin/env python3
"""
consumer.py
- Retrieves the 'candidate' (probabilistic prime) records from the database
- First, performs a larger trial-division, then a Pollard-Rho trial
- Writes the factors it finds to the database (and sets the status to 'done')
- Continues where it left off after the restart
"""
import sqlite3, math, random, time, argparse
from datetime import datetime
import sys

sys.set_int_max_str_digits(999999999) # Set max string to integer

###########################
# Factorization helpers
###########################
def miller_rabin(n, k=20):
    if n < 2: return False
    small_primes=[2,3,5,7,11,13,17,19,23,29]
    for p in small_primes:
        if n % p == 0:
            return n == p
    d=n-1; s=0
    while d%2==0:
        d//=2; s+=1
    def check(a,s,d,n):
        x = pow(a,d,n)
        if x==1 or x==n-1: return True
        for _ in range(s-1):
            x = (x*x) % n
            if x==n-1: return True
        return False
    for _ in range(k):
        a = random.randrange(2,n-1)
        if not check(a,s,d,n): return False
    return True

def pollards_rho(n):
    if n%2==0: return 2
    if n%3==0: return 3
    while True:
        c = random.randrange(1, n-1)
        x = random.randrange(2, n-1)
        y = x
        d = 1
        f = lambda v: (v*v + c) % n
        while d == 1:
            x = f(x)
            y = f(f(y))
            d = math.gcd(abs(x-y), n)
        if d != n:
            return d

def factor(n, trial_limit=100000):
    n = int(n)
    if n == 1: return []
    # trial division small primes
    factors=[]
    for p in [2]:
        while n%p==0:
            factors.append(p); n//=p
    p=3
    while p*p <= n and p <= trial_limit:
        while n%p==0:
            factors.append(p); n//=p
        p += 2
    if n==1:
        return factors
    # if remaining is small prime:
    if miller_rabin(n, k=20):
        factors.append(n)
        return factors
    # try pollard-rho recursively
    d = pollards_rho(n)
    if d is None:
        return factors
    factors += factor(d, trial_limit=trial_limit)
    factors += factor(n//d, trial_limit=trial_limit)
    return sorted(factors)

###########################
# DB helpers
###########################
def init_db(conn):
    c = conn.cursor()
    # assume producer already created schema; we proceed
    conn.commit()

def fetch_candidates(conn, limit=10):
    c = conn.cursor()
    c.execute("SELECT idx, euclid FROM euclid WHERE status='candidate' AND (small_factor IS NULL OR small_factor='') ORDER BY idx LIMIT ?", (limit,))
    return c.fetchall()

def update_result(conn, idx, small_factor_list, status):
    now = datetime.utcnow().isoformat()
    sf = ",".join(str(x) for x in small_factor_list) if small_factor_list else None
    c = conn.cursor()
    c.execute("UPDATE euclid SET small_factor = ?, status = ?, updated_at = ? WHERE idx = ?", (sf, status, now, idx))
    conn.commit()

###########################
# Main loop
###########################
def run_consumer(db_path, batch=5, trial_limit=1000000, pollard_rounds=3, sleep_seconds=0):
    conn = sqlite3.connect(db_path, timeout=30)
    init_db(conn)
    while True:
        candidates = fetch_candidates(conn, limit=batch)
        if not candidates:
            print("No candidates found. Sleeping.")
            time.sleep(5)
            continue
        for idx, euclid_str in candidates:
            n = int(euclid_str)
            print(f"[idx={idx}] processing (digits={len(euclid_str)})")
            # first try stronger trial division up to trial_limit
            factors = factor(n, trial_limit=trial_limit)
            if len(factors) > 1:
                # composite with factorization
                print(f" idx={idx} composite. factors sample: {factors[:5]}")
                update_result(conn, idx, factors, 'done')
                continue
            # If factor list is single n, it was proven prime by factor routine (unlikely here)
            if len(factors)==1 and factors[0]==n:
                print(f" idx={idx} fully factored as prime -> unlikely but marking 'done'")
                update_result(conn, idx, [n], 'done')
                continue
            # else, try a few pollard-rho attempts (factor() already uses pollard)
            # If none found, leave as candidate (or mark 'needs_more_work')
            print(f" idx={idx} needs more work; left as candidate or marked 'needs_more_work'")
            update_result(conn, idx, None, 'candidate')  # no factor found, still candidate
        if sleep_seconds>0:
            time.sleep(sleep_seconds)

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="euclid.db")
    parser.add_argument("--batch", type=int, default=3)
    parser.add_argument("--trial", type=int, default=1000000, help="trial division limit")
    parser.add_argument("--sleep", type=float, default=0)
    args = parser.parse_args()
    run_consumer(args.db, batch=args.batch, trial_limit=args.trial, sleep_seconds=args.sleep)