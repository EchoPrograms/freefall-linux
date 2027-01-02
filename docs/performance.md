# Performance of the program itself

Measured on 2 January 2027 on a Ryzen AI 7 350 with 30 GB of memory, on private copies of Freefall's own programs with a
synthetic voice. Other work was running, so compare the numbers within a row, not between rows.

## Changed

| What | Before | After |
|---|---|---|
| Standby while somebody talks nearby, processor use (one core = 100%) | 191%, 198% | 76%, 127% |
| First spoken sentence after the voice was swapped to disk | 1.7 to 2.1 s | 0.6 to 0.9 s |

- **Standby listens with 2 threads instead of 8** (`listen.py`). All talk in the room is recognised to find the name. With
  8 threads a short clip takes 60 ms and 463 ms of processor time; with 2 threads about 120 ms and 240 ms. Freefall noticed
  its name about 0.13 s later in the test, and never missed it. Awake it still uses 8 threads, so replies are not slower.
- **The voice wakes while the user speaks** (`app.py`). After idle hours 634 MB of the voice was in the swap file. After
  60 s without speech, the next request first makes one short word that is never played. Talk in the room does not do this.
  The gain is complete only if the reply comes at least 1.5 s after the request starts.

Forbidding swap for the voice was also tested. It works (0.5 s), but holds about 500 MB of memory all the time, so it was not used.

## Idle load that is fine

| Part | Load |
|---|---|
| Microphone open in a quiet room | 1.7% of a core |
| Bar | 0.7% |
| Phone service | 0.5% |
| Keyboard blackout, only while the screen is hidden | 0.4% |
| Guide, accessibility helper, background agents service | 0.1% or less |

Over almost 7 hours the recogniser averaged 33% of a core. Nearly all of that was recognising speech.

## Not changed, most useful first

1. **Opening an app**: `launch_app.py --lookup` takes 148 ms, and a second start of the same script follows. Doing both in one
   call should save roughly that much on every "open".
2. **Window lookups**: each `hyprctl` start takes 5 ms; asking the compositor's socket takes under 0.3 ms. An action makes several.
3. **The local decision model** (`flm serve --decision`) holds 683 MB. It could stop after a long idle time, but then the first
   instant command would be slow.
4. **Keyboard blackout** checks 10 times a second. Waiting for the kernel's notice would avoid that, but needs a test on the real
   keyboard, or it may light up briefly.
5. **Screenshots** take 16 ms to grab and 18 ms to shrink. Other formats were not faster, so there is nothing to gain there.

Background agents run as separate Claude or Codex processes of about 200 MB each. Their number, not Freefall, sets that cost.
