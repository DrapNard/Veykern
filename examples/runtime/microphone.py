"""Guest capture demand monitor. Host authorization is independent of this helper."""
import os
import errno
import signal
import subprocess
import sys
import time


def pactl(kind):
    return subprocess.check_output(['pactl','list','short',kind], text=True, timeout=3).splitlines()


def wants_capture():
    sources=[line.split('\t') for line in pactl('sources')]
    ids={row[0] for row in sources if len(row)>1 and row[1]=='veykern-mic'}
    return any(len(row)>1 and row[1] in ids for row in (line.split('\t') for line in pactl('source-outputs')))


def stop_child(child):
    if child is None: return
    if child.poll() is None:
        child.terminate()
        try: child.wait(timeout=1)
        except subprocess.TimeoutExpired: child.kill(); child.wait()


def start_capture(fifo):
    # Don't block waiting for the local audio server to open its pipe.
    fd=os.open(fifo,os.O_WRONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
    try:
        os.set_blocking(fd,True)
        return subprocess.Popen(['socat','-u','VSOCK-CONNECT:2:41002','STDOUT'],stdin=subprocess.DEVNULL,stdout=fd)
    finally: os.close(fd)


def monitor(fifo, *, demand=wants_capture, connect=start_capture, delay=time.sleep):
    child=None; attempted=False
    try:
        while True:
            try: active=demand()
            except (OSError,subprocess.SubprocessError):
                # Detection failure must not continue an existing capture.
                stop_child(child); child=None; attempted=False
                delay(0.5); continue
            if not active:
                stop_child(child); child=None; attempted=False
            elif not attempted:
                try: child=connect(fifo)
                except OSError as exc:
                    if exc.errno not in (errno.ENXIO,errno.EAGAIN): raise
                else: attempted=True
            # A denial or disconnected recorder is not a fatal application error.
            # Do not retry until all capture clients release this source.
            delay(0.25)
    finally: stop_child(child)


if __name__=='__main__':
    def stop(signum,frame): raise SystemExit(0)
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP): signal.signal(sig,stop)
    monitor(sys.argv[1])
