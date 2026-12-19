"""Shared isolated application-control support. Never logs authentication keys."""
import json,os,socket,subprocess,time
from pathlib import Path

def authenticate(channel, token_path):
    """Authenticate once, before making application requests. Never log the secret."""
    if token_path.stat().st_mode & 0o077:
        raise RuntimeError('Control token permissions too broad')
    token = token_path.read_text().strip()
    if not token:
        raise RuntimeError('Empty control token')
    payload = {'id': 0, 'method': 'auth', 'params': {'token': token}}
    channel.write((json.dumps(payload)+'\n').encode())
    reply = json.loads(channel.readline().decode())
    if not reply.get('ok') or not reply.get('result', {}).get('authenticated'):
        raise RuntimeError('Control authentication failed')


def pdf_control(base):
    """Select a private ephemeral port. PdfCraft creates the owner-only token file."""
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix='control-', dir=str(base)))
    token = folder/'control.token'
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1', 0))
        port = reserve.getsockname()[1]
    return token, ['--control', str(port), '--control-token-file', str(token)]


def wait_pdf(process, token, args):
    until = time.monotonic() + 45
    while time.monotonic() < until:
        if process.poll() is not None:
            raise RuntimeError('PdfCraft exited during startup')
        if token.is_file() and token.stat().st_size:
            if token.stat().st_mode & 0o077:
                raise RuntimeError('Control token permissions too broad')
            try:
                with socket.create_connection(('127.0.0.1', int(args[1])), timeout=2):
                    return
            except OSError:
                pass
        time.sleep(.2)
    raise RuntimeError('PdfCraft control unavailable')


class App:
    def __init__(self,base,port,binary='/usr/bin/wordcraft-vaio',file=None,extra_env=None,profile=None,prefs=False):
        self.base=Path(base);self.base.mkdir(parents=True,exist_ok=True)
        self.profile=Path(profile) if profile else self.base/('profile-'+str(int(time.time()*1000)))
        self.log=(self.base/'app.log').open('a')
        env=dict(os.environ,DISPLAY=':0',WORDCRAFT_PROFILE_DIR=str(self.profile),WORDCRAFT_NO_PREFS='1')
        if prefs:env.pop('WORDCRAFT_NO_PREFS',None)
        env.update(extra_env or {})
        self.process=subprocess.Popen([binary,'--control',str(port)]+([str(file)] if file else []),env=env,
            stdin=subprocess.DEVNULL,stdout=self.log,stderr=self.log)
        self.connection=None;self.serial=0;self.timings=[]
        until=time.monotonic()+30
        while time.monotonic()<until:
            if self.process.poll() is not None:raise RuntimeError('App exited at startup')
            try:
                token_path=self.profile/('control-key.local-'+str(port))
                if not token_path.is_file():
                    time.sleep(.2);continue
                self.connection=socket.create_connection(('127.0.0.1',port),timeout=30)
                self.channel=self.connection.makefile('rwb',buffering=0)
                authenticate(self.channel,token_path)
                return
            except OSError:time.sleep(.2)
        self.close();raise RuntimeError('Control connection did not start')
    def request(self,method,params=None):
        self.serial+=1;at=time.monotonic()
        self.channel.write((json.dumps({'id':self.serial,'method':method,'params':params or {}})+'\n').encode())
        response=json.loads(self.channel.readline().decode())
        self.timings.append({'action':method,'seconds':round(time.monotonic()-at,3)})
        if not response.get('ok'):raise RuntimeError(method+': '+str(response.get('error')))
        return response.get('result')
    def execute(self,command,params=None):
        return self.request('engine.execute',{'command':command,'params':params or {}})
    def close(self):
        if self.process.poll() is None and self.connection:
            try:self.request('app.quit');self.process.wait(timeout=8)
            # A disposable document may refuse to quit after a failed check.
            # Reap only our child below and preserve the original test error.
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):pass
        if self.process.poll() is None:self.process.terminate();self.process.wait(timeout=10)
        if self.connection:self.connection.close()
        self.log.close()
