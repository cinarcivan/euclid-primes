#!/usr/bin/env python3
"""
producer.py
- Calculations: primorial (incremental), E = primorial + 1
- Tests with Miller-Rabin
- Writes results to SQLite DB
- Continues where it left off after restart
"""
import sqlite3, time, math, random, argparse, json
from datetime import datetime
import sys

sys.set_int_max_str_digits(999999999) # Set max string to integer

###########################
# Basic number utilities
###########################
def miller_rabin(n, k=12):
    if n < 2: return False
    small_primes = [2,3,5,7,11,13,17,19,23,29]
    for p in small_primes:
        if n % p == 0:
            return n == p
    d = n-1
    s = 0
    while d % 2 == 0:
        d//=2; s+=1
    def check(a, s, d, n):
        x = pow(a, d, n)
        if x==1 or x==n-1: return True
        for _ in range(s-1):
            x = (x*x) % n
            if x==n-1: return True
        return False
    for _ in range(k):
        a = random.randrange(2, n-1)
        if not check(a, s, d, n): return False
    return True

def find_small_factor(n, limit=200000):
    if n % 2 == 0: return 2
    p = 3
    while p <= limit and p*p <= n:
        if n % p == 0:
            return p
        p += 2
    return None

###########################
# DB helpers
###########################
def init_db(conn):
    c = conn.cursor()
    c.execute("""
    CREATE TABLE IF NOT EXISTS primes (
        idx INTEGER PRIMARY KEY, -- 1-based
        p INTEGER NOT NULL
    )""")
    c.execute("""
    CREATE TABLE IF NOT EXISTS euclid (
        idx INTEGER PRIMARY KEY, -- n, equals number of primes used
        last_prime INTEGER NOT NULL,
        primorial TEXT NOT NULL, -- decimal string
        euclid TEXT NOT NULL,     -- primorial + 1
        bits INTEGER,
        is_probable_prime INTEGER, -- 0/1
        small_factor TEXT,         -- decimal string or NULL
        status TEXT NOT NULL,      -- 'done' or 'candidate'
        mr_rounds INTEGER,
        created_at TEXT,
        updated_at TEXT
    )""")
    conn.commit()

def get_last_prime_record(conn):
    c = conn.cursor()
    c.execute("SELECT idx, p FROM primes ORDER BY idx DESC LIMIT 1")
    row = c.fetchone()
    return row

def append_prime(conn, idx, p):
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO primes (idx, p) VALUES (?, ?)", (idx, p))
    conn.commit()

def insert_euclid_row(conn, idx, last_prime, primorial_str, euclid_str, bits, is_prob, small_factor, status, mr_rounds):
    now = datetime.utcnow().isoformat()
    c = conn.cursor()
    c.execute("""INSERT OR REPLACE INTO euclid
        (idx, last_prime, primorial, euclid, bits, is_probable_prime, small_factor, status, mr_rounds, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (idx, last_prime, primorial_str, euclid_str, bits, 1 if is_prob else 0, small_factor, status, mr_rounds, now, now))
    conn.commit()

###########################
# Prime generator helpers
###########################
def next_prime_after(conn, last_p):
    # simple incremental primality with stored primes
    if last_p < 2:
        return 2
    candidate = last_p + 1 if last_p == 2 else last_p + 2
    # load primes (sufficiently) for trial division
    c = conn.cursor()
    c.execute("SELECT p FROM primes ORDER BY idx")
    known = [r[0] for r in c.fetchall()]
    if not known:
        known = [2]
    while True:
        is_prime=True
        r = int(math.isqrt(candidate))
        for p in known:
            if p > r: break
            if candidate % p == 0:
                is_prime=False; break
        if is_prime:
            return candidate
        candidate += 1 if candidate==2 else 2

###########################
# Main loop
###########################
def run_producer(db_path, target=None, mr_rounds=12, small_trial_limit=200000, sleep_seconds=0):
    conn = sqlite3.connect(db_path, timeout=30)
    init_db(conn)
    last = get_last_prime_record(conn)
    if last is None:
        # start from scratch
        idx = 0
        primorial = 1
        last_prime = 1
    else:
        idx, last_prime = last
        # get primorial from euclid table at this idx (if exists)
        c = conn.cursor()
        c.execute("SELECT primorial FROM euclid WHERE idx=?", (idx,))
        row = c.fetchone()
        if row:
            primorial = int(row[0])
        else:
            # reconstruct primorial by multiplying primes table up to idx
            c.execute("SELECT p FROM primes WHERE idx <= ? ORDER BY idx", (idx,))
            ps = [r[0] for r in c.fetchall()]
            primorial = 1
            for p in ps: primorial *= p

    print("Resuming at idx =", idx, "last_prime =", last_prime)
    # main incremental loop
    while True:
        if target is not None and idx >= target:
            print("Reached target idx:", target); break
        # get next prime
        p = next_prime_after(conn, last_prime)
        idx += 1
        append_prime(conn, idx, p)
        last_prime = p
        primorial *= p
        E = primorial + 1
        bits = E.bit_length()
        t0 = time.time()
        is_prob = miller_rabin(E, k=mr_rounds)
        t1 = time.time()
        small_factor = None
        status = 'candidate' if is_prob else 'done'
        if not is_prob:
            sf = find_small_factor(E, limit=small_trial_limit)
            if sf:
                small_factor = str(sf)
            else:
                small_factor = None
        insert_euclid_row(conn, idx, p, str(primorial), str(E), bits, is_prob, small_factor, status, mr_rounds)
        print(f"[idx={idx}] last_prime={p} bits={bits} probable_prime={is_prob} small_factor={small_factor} time_ms={int((t1-t0)*1000)}")
        if sleep_seconds>0:
            time.sleep(sleep_seconds)

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="euclid.db")
    parser.add_argument("--target", type=int, default=None, help="Up to which idx will be produced (optional)")
    parser.add_argument("--mr", type=int, default=12, help="Miller-Rabin tours")
    parser.add_argument("--trial", type=int, default=200000, help="Small factor search limit")
    parser.add_argument("--sleep", type=float, default=0, help="Waiting time between iterations (s)")
    args = parser.parse_args()
    run_producer(args.db, args.target, mr_rounds=args.mr, small_trial_limit=args.trial, sleep_seconds=args.sleep)