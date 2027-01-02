"""
Garmin's two-step verification codes, on their way from the athlete to a running
sync. garmin-givemydata prints a line when Garmin asks for a code and reads it
from its stdin (GARMIN_MFA_STDIN); garmin_sync.py passes those lines here, and
/api/sync/code the athlete's code. Codes are never stored or logged.
"""
import time

from errors import UserError

WAIT = 600  # seconds the athlete has to enter the code

# Why a sync stopped, as saved on its SyncJob. Automatic syncs pause after either
NEEDED = ('Garmin wants a code before it can sync. Press Sync and enter the code when asked. '
          'Automatic syncs are paused until then.')
NOT_ENTERED = ("Garmin asked for a code, and sign-in wasn't finished within 10 minutes. "
               'Press Sync to get a new code. Automatic syncs are paused until then.')
STOPPED = (NEEDED, NOT_ENTERED)


def with_key(message):
    """The same for an athlete with a Garmin key, whose automatic syncs carry on with it"""
    return message.replace('Automatic syncs are paused until then.',
                           'Until then, syncs only get what your Garmin key can: '
                           'runs, sleep and HRV, but not training readiness, race predictions or shoes.')

# What garmin-givemydata prints
_ASKED, _REJECTED, _SIGNED_IN = 'MFA required!', 'MFA code rejected', 'Login successful!'
_NOBODY_TO_ASK = 'MFA required, but'

_waiting = {}  # sync job id -> CodeRequest


class CodeRequest:
    def __init__(self, process):
        self.process = process
        self.state = 'needed'  # needed | checking | rejected
        self.since = time.time()

    def expired(self):
        return time.time() - self.since > WAIT


def heard(line, job_id, process):
    """Follow a line of the sync's output. Returns 'asked', 'signed_in' or
    'nobody_to_ask' when it changes what the sync should do, else None"""
    if _NOBODY_TO_ASK in line:
        return 'nobody_to_ask'
    if _ASKED in line:
        _waiting[job_id] = CodeRequest(process)
        return 'asked'
    request = _waiting.get(job_id)
    if request and _REJECTED in line:
        request.state = 'rejected'
    elif request and _SIGNED_IN in line:
        return 'signed_in'
    return None


def waiting(job_id):
    """The job's CodeRequest while Garmin is waiting for its code, else None"""
    return _waiting.get(job_id)


def done(job_id):
    _waiting.pop(job_id, None)


def submit(job_id, code):
    """Hand the athlete's code to the sync"""
    code = ''.join(str(code or '').split())
    if not (code.isascii() and code.isdigit()):
        raise UserError('Enter the code from Garmin, digits only')
    request = _waiting.get(job_id)
    if not request:
        raise UserError("Garmin isn't waiting for a code. Press Sync to start again")
    if request.state == 'checking':
        raise UserError('Garmin is still checking the last code')
    request.state = 'checking'
    try:
        request.process.stdin.write(code + '\n')
        request.process.stdin.flush()
    except (OSError, ValueError):
        raise UserError('That sync has stopped. Press Sync to start again')
